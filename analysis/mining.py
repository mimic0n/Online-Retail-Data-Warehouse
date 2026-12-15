"""Data Mining on Online Retail II Data Warehouse (RFM, Market Basket, Anomaly Detection).

Run from project root:
    python -m analysis.mining --source-mode db
    python -m analysis.mining --source-mode db --write-db
    python -m analysis.mining --source-mode xlsx
"""
import argparse
import csv
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from etl import config
from etl.clean import clean
from etl.extract import sheets

NON_MERCHANDISE_CODES = frozenset({
    'M', 'DOT', 'POST', 'D', 'C2', 'B', 'PADS', 'CRUK', 'AMAZONFEE',
    'BANK CHARGES', 'ADJUST', 'ADJUST2', 'TEST001', 'TEST002', 'SP1002',
})


def is_merchandise(stock_code: str) -> bool:
    code = stock_code.strip().upper()
    if code in NON_MERCHANDISE_CODES:
        return False
    if code.startswith('GIFT_') or code.startswith('DCGS'):
        return False
    return True


def iter_records_from_db(database_url: str):
    import psycopg2
    conn = psycopg2.connect(database_url)
    try:
        with conn.cursor(name='mining_stream') as cur:
            cur.itersize = 50000
            cur.execute("""
                SELECT f.invoice_no, f.invoice_datetime, p.stock_code, p.description,
                       c.customer_id, k.country, f.quantity, f.line_amount, f.transaction_type
                FROM dw.fact_sales f
                JOIN dw.dim_product p USING (product_key)
                JOIN dw.dim_customer c USING (customer_key)
                JOIN dw.dim_country k USING (country_key)
            """)
            for row in cur:
                yield row
    finally:
        conn.close()


def iter_records_from_xlsx(source_path: str):
    for _, records in sheets(source_path):
        for _, raw in records:
            try:
                inv, dt, _, stock, desc, cust, country, qty, _, amount, kind = clean(raw)
            except ValueError:
                continue
            yield (inv, dt, stock, desc or 'Unknown product', cust, country, qty, amount, kind)


def _quintile_scores(values_by_key: dict, reverse: bool = False) -> dict:
    """Assign 1..5 quintile scores deterministically. Higher score is better."""
    items = sorted(values_by_key.items(), key=lambda kv: (kv[1], kv[0]), reverse=reverse)
    n = len(items)
    if n == 0:
        return {}
    scores = {}
    for idx, (key, _) in enumerate(items):
        # idx 0..n-1 -> bucket 1..5
        bucket = min(5, int(idx * 5 / n) + 1)
        scores[key] = bucket
    return scores


def assign_rfm_segment(r: int, f: int, m: int) -> str:
    if r >= 4 and f >= 4 and m >= 4:
        return 'Champions'
    if r >= 3 and f >= 3:
        return 'Loyal Customers'
    if m >= 4 and r >= 3:
        return 'Big Spenders'
    if r >= 4 and f <= 2:
        return 'New / Promising'
    if r <= 2 and (f >= 3 or m >= 3):
        return 'At Risk'
    if r <= 2 and f <= 2 and m <= 2:
        return 'Hibernating / Lost'
    return 'Need Attention'


def compute_rfm(customer_last_dt: dict, customer_invoices: dict, customer_monetary: dict, max_dt: datetime):
    snapshot_dt = max_dt + timedelta(days=1)
    recency = {c: (snapshot_dt - dt).days for c, dt in customer_last_dt.items()}
    frequency = {c: len(invs) for c, invs in customer_invoices.items()}
    monetary = {c: amt for c, amt in customer_monetary.items()}

    # Lower recency days is better -> reverse=True assigns 5 to smallest days
    r_scores = _quintile_scores(recency, reverse=True)
    f_scores = _quintile_scores(frequency, reverse=False)
    m_scores = _quintile_scores(monetary, reverse=False)

    rows = []
    seg_summary = defaultdict(lambda: {'customers': 0, 'total_monetary': Decimal(0), 'recency_sum': 0, 'freq_sum': 0})
    for cust in sorted(recency):
        r, f, m = r_scores[cust], f_scores[cust], m_scores[cust]
        seg = assign_rfm_segment(r, f, m)
        mon = monetary[cust]
        rows.append({
            'customer_id': cust,
            'recency_days': recency[cust],
            'frequency': frequency[cust],
            'monetary': round(mon, 2),
            'r_score': r,
            'f_score': f,
            'm_score': m,
            'rfm_score': f'{r}{f}{m}',
            'segment': seg,
        })
        s = seg_summary[seg]
        s['customers'] += 1
        s['total_monetary'] += mon
        s['recency_sum'] += recency[cust]
        s['freq_sum'] += frequency[cust]

    rows.sort(key=lambda x: (-x['monetary'], x['customer_id']))
    total_monetary = sum(monetary.values(), Decimal(0))
    summary = []
    for seg, s in sorted(seg_summary.items(), key=lambda kv: -kv[1]['total_monetary']):
        cnt = s['customers']
        summary.append({
            'segment': seg,
            'customers': cnt,
            'customer_share_pct': round(cnt / len(rows) * 100, 2) if rows else 0.0,
            'total_monetary': str(round(s['total_monetary'], 2)),
            'revenue_share_pct': float(round(s['total_monetary'] / total_monetary * 100, 2)) if total_monetary else 0.0,
            'avg_recency_days': round(s['recency_sum'] / cnt, 1),
            'avg_frequency': round(s['freq_sum'] / cnt, 1),
            'avg_monetary': str(round(s['total_monetary'] / cnt, 2)),
        })
    return rows, summary, str(snapshot_dt.date())


def compute_market_basket(baskets: dict, descriptions: dict, min_support: float = 0.01, min_confidence: float = 0.30, top_k: int = 50):
    n_baskets = len(baskets)
    if n_baskets == 0:
        return [], {'baskets': 0, 'frequent_items': 0, 'rules_found': 0}

    min_count = max(2, math.ceil(n_baskets * min_support))
    item_counts = Counter()
    for items in baskets.values():
        item_counts.update(items)

    frequent_items = {item for item, cnt in item_counts.items() if cnt >= min_count}
    pair_counts = Counter()
    for items in baskets.values():
        freq_in_basket = sorted(items & frequent_items)
        if len(freq_in_basket) >= 2:
            pair_counts.update(combinations(freq_in_basket, 2))

    rules = []
    for (a, b), pair_cnt in pair_counts.items():
        if pair_cnt < min_count:
            continue
        support = pair_cnt / n_baskets
        for ant, cons in ((a, b), (b, a)):
            conf = pair_cnt / item_counts[ant]
            if conf < min_confidence:
                continue
            cons_support = item_counts[cons] / n_baskets
            lift = conf / cons_support
            if lift <= 1.0:
                continue
            rules.append({
                'antecedent_code': ant,
                'antecedent_desc': descriptions.get(ant, 'Unknown product'),
                'consequent_code': cons,
                'consequent_desc': descriptions.get(cons, 'Unknown product'),
                'pair_count': pair_cnt,
                'support': round(support, 4),
                'confidence': round(conf, 4),
                'lift': round(lift, 2),
            })

    rules.sort(key=lambda r: (-r['lift'], -r['pair_count'], r['antecedent_code'], r['consequent_code']))
    meta = {
        'baskets': n_baskets,
        'min_support': min_support,
        'min_support_count': min_count,
        'min_confidence': min_confidence,
        'frequent_items': len(frequent_items),
        'rules_found': len(rules),
    }
    return rules[:top_k], meta


def compute_anomalies(invoice_stats: dict, z_threshold: float = 3.0, top_k: int = 50):
    by_kind = defaultdict(list)
    for key, info in invoice_stats.items():
        by_kind[key[1]].append((key[0], info))

    anomalies = []
    kind_stats = {}
    for kind, items in by_kind.items():
        amounts = [float(abs(info['amount'])) for _, info in items]
        if len(amounts) < 2:
            continue
        mean_val = statistics.fmean(amounts)
        stdev_val = statistics.stdev(amounts)
        median_val = statistics.median(amounts)
        cutoff = mean_val + z_threshold * stdev_val
        flagged = 0
        for inv_no, info in items:
            abs_amt = float(abs(info['amount']))
            z = (abs_amt - mean_val) / stdev_val if stdev_val > 0 else 0.0
            if z >= z_threshold:
                flagged += 1
                anomalies.append({
                    'invoice_no': inv_no,
                    'transaction_type': kind,
                    'customer_id': info['customer_id'] or 'UNKNOWN',
                    'country': info['country'],
                    'invoice_datetime': info['dt'].isoformat(sep=' ', timespec='seconds'),
                    'line_count': info['lines'],
                    'total_amount': round(info['amount'], 2),
                    'abs_amount': round(abs(info['amount']), 2),
                    'z_score': round(z, 2),
                    'anomaly_reason': f'{kind}_HIGH_VALUE_Z>={z_threshold:g}',
                })
        kind_stats[kind] = {
            'invoices': len(items),
            'mean_abs_amount': round(mean_val, 2),
            'median_abs_amount': round(median_val, 2),
            'stdev_abs_amount': round(stdev_val, 2),
            'z_cutoff_amount': round(cutoff, 2),
            'flagged_count': flagged,
        }

    anomalies.sort(key=lambda x: (-x['abs_amount'], x['invoice_no']))
    return anomalies[:top_k], kind_stats


def run_mining(records_iter, min_support: float = 0.01, min_confidence: float = 0.30, z_threshold: float = 3.0):
    customer_last_dt = {}
    customer_invoices = defaultdict(set)
    customer_monetary = defaultdict(Decimal)
    baskets = defaultdict(set)
    descriptions = {}
    desc_dt = {}
    invoice_stats = {}
    max_dt = None
    rows_processed = 0

    for inv, dt, stock, desc, cust, country, qty, amount, kind in records_iter:
        rows_processed += 1
        if max_dt is None or dt > max_dt:
            max_dt = dt
        if desc and (stock not in desc_dt or dt >= desc_dt[stock]):
            descriptions[stock] = desc
            desc_dt[stock] = dt

        inv_key = (inv, kind)
        st = invoice_stats.get(inv_key)
        if st is None:
            invoice_stats[inv_key] = {
                'dt': dt, 'customer_id': cust, 'country': country, 'lines': 1, 'amount': amount,
            }
        else:
            st['lines'] += 1
            st['amount'] += amount
            if dt > st['dt']:
                st['dt'] = dt

        if kind == 'SALE':
            if cust is not None:
                if cust not in customer_last_dt or dt > customer_last_dt[cust]:
                    customer_last_dt[cust] = dt
                customer_invoices[cust].add(inv)
                customer_monetary[cust] += amount
            if is_merchandise(stock):
                baskets[inv].add(stock)

    if max_dt is None:
        raise ValueError('No valid records found for mining')

    rfm_rows, rfm_summary, snapshot_date = compute_rfm(
        customer_last_dt, customer_invoices, customer_monetary, max_dt
    )
    basket_rules, basket_meta = compute_market_basket(
        baskets, descriptions, min_support=min_support, min_confidence=min_confidence
    )
    anomalies, anomaly_stats = compute_anomalies(invoice_stats, z_threshold=z_threshold)

    return {
        'rows_processed': rows_processed,
        'snapshot_date': snapshot_date,
        'rfm_rows': rfm_rows,
        'rfm_summary': rfm_summary,
        'basket_rules': basket_rules,
        'basket_meta': basket_meta,
        'anomalies': anomalies,
        'anomaly_stats': anomaly_stats,
    }


def write_outputs(results: dict, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)

    def _dump_csv(path: Path, rows: list, fieldnames: list):
        with path.open('w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)

    _dump_csv(
        out_dir / 'rfm_segments.csv',
        results['rfm_rows'],
        ['customer_id', 'recency_days', 'frequency', 'monetary', 'r_score', 'f_score', 'm_score', 'rfm_score', 'segment'],
    )
    _dump_csv(
        out_dir / 'market_basket_rules.csv',
        results['basket_rules'],
        ['antecedent_code', 'antecedent_desc', 'consequent_code', 'consequent_desc', 'pair_count', 'support', 'confidence', 'lift'],
    )
    _dump_csv(
        out_dir / 'anomaly_invoices.csv',
        results['anomalies'],
        ['invoice_no', 'transaction_type', 'customer_id', 'country', 'invoice_datetime', 'line_count', 'total_amount', 'abs_amount', 'z_score', 'anomaly_reason'],
    )

    summary = {
        'rows_processed': results['rows_processed'],
        'snapshot_date': results['snapshot_date'],
        'rfm': {
            'known_customers': len(results['rfm_rows']),
            'segments': results['rfm_summary'],
        },
        'market_basket': {
            'meta': results['basket_meta'],
            'top_10_rules': results['basket_rules'][:10],
        },
        'anomaly_detection': {
            'stats': results['anomaly_stats'],
            'top_15_anomalies': [
                {**a, 'total_amount': str(a['total_amount']), 'abs_amount': str(a['abs_amount'])}
                for a in results['anomalies'][:15]
            ],
        },
    }
    (out_dir / 'mining_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    return summary


def write_to_postgres(database_url: str, results: dict):
    import psycopg2
    from etl.load_fact import copy_rows

    with psycopg2.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute('CREATE SCHEMA IF NOT EXISTS analytics;')
            cur.execute("""
                CREATE TABLE IF NOT EXISTS analytics.rfm_segments (
                    customer_id text PRIMARY KEY,
                    recency_days integer NOT NULL,
                    frequency integer NOT NULL,
                    monetary numeric(14,2) NOT NULL,
                    r_score smallint NOT NULL,
                    f_score smallint NOT NULL,
                    m_score smallint NOT NULL,
                    rfm_score char(3) NOT NULL,
                    segment text NOT NULL
                );
                CREATE TABLE IF NOT EXISTS analytics.market_basket_rules (
                    antecedent_code text NOT NULL,
                    antecedent_desc text NOT NULL,
                    consequent_code text NOT NULL,
                    consequent_desc text NOT NULL,
                    pair_count integer NOT NULL,
                    support numeric(8,4) NOT NULL,
                    confidence numeric(8,4) NOT NULL,
                    lift numeric(10,2) NOT NULL,
                    PRIMARY KEY (antecedent_code, consequent_code)
                );
                CREATE TABLE IF NOT EXISTS analytics.anomaly_invoices (
                    invoice_no text NOT NULL,
                    transaction_type text NOT NULL,
                    customer_id text NOT NULL,
                    country text NOT NULL,
                    invoice_datetime timestamp NOT NULL,
                    line_count integer NOT NULL,
                    total_amount numeric(14,2) NOT NULL,
                    abs_amount numeric(14,2) NOT NULL,
                    z_score numeric(10,2) NOT NULL,
                    anomaly_reason text NOT NULL,
                    PRIMARY KEY (invoice_no, transaction_type)
                );
            """)
            cur.execute('TRUNCATE analytics.rfm_segments, analytics.market_basket_rules, analytics.anomaly_invoices;')
            copy_rows(
                cur, 'analytics.rfm_segments',
                'customer_id,recency_days,frequency,monetary,r_score,f_score,m_score,rfm_score,segment',
                [(r['customer_id'], r['recency_days'], r['frequency'], r['monetary'],
                  r['r_score'], r['f_score'], r['m_score'], r['rfm_score'], r['segment']) for r in results['rfm_rows']],
            )
            copy_rows(
                cur, 'analytics.market_basket_rules',
                'antecedent_code,antecedent_desc,consequent_code,consequent_desc,pair_count,support,confidence,lift',
                [(r['antecedent_code'], r['antecedent_desc'], r['consequent_code'], r['consequent_desc'],
                  r['pair_count'], r['support'], r['confidence'], r['lift']) for r in results['basket_rules']],
            )
            copy_rows(
                cur, 'analytics.anomaly_invoices',
                'invoice_no,transaction_type,customer_id,country,invoice_datetime,line_count,total_amount,abs_amount,z_score,anomaly_reason',
                [(r['invoice_no'], r['transaction_type'], r['customer_id'], r['country'], r['invoice_datetime'],
                  r['line_count'], r['total_amount'], r['abs_amount'], r['z_score'], r['anomaly_reason']) for r in results['anomalies']],
            )


def main():
    p = argparse.ArgumentParser(description='Data Mining (RFM, Market Basket, Anomaly Detection) on Online Retail II')
    p.add_argument('--source-mode', choices=['db', 'xlsx'], default='db',
                   help='Read from PostgreSQL DW (db) or directly from workbook (xlsx)')
    p.add_argument('--source', default=config.SOURCE_FILE, help='XLSX path when --source-mode xlsx')
    p.add_argument('--output-dir', default=str(ROOT / 'analysis' / 'results'))
    p.add_argument('--min-support', type=float, default=0.01)
    p.add_argument('--min-confidence', type=float, default=0.30)
    p.add_argument('--z-threshold', type=float, default=3.0)
    p.add_argument('--write-db', action='store_true', help='Also materialize results into PostgreSQL schema analytics')
    args = p.parse_args()

    records = (
        iter_records_from_db(config.DATABASE_URL)
        if args.source_mode == 'db'
        else iter_records_from_xlsx(args.source)
    )
    results = run_mining(
        records,
        min_support=args.min_support,
        min_confidence=args.min_confidence,
        z_threshold=args.z_threshold,
    )
    summary = write_outputs(results, Path(args.output_dir))
    if args.write_db:
        write_to_postgres(config.DATABASE_URL, results)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
