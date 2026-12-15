import unittest
from datetime import datetime
from decimal import Decimal
from analysis.mining import is_merchandise, run_mining


class MiningTest(unittest.TestCase):
    def test_is_merchandise_filters_fee_and_manual_codes(self):
        self.assertTrue(is_merchandise('22423'))
        self.assertTrue(is_merchandise('85123A'))
        for code in ['M', 'm', 'DOT', 'POST', 'BANK CHARGES', 'DCGS0058', 'gift_0001_10']:
            self.assertFalse(is_merchandise(code), f'Expected {code} to be non-merchandise')

    def test_run_mining_rfm_basket_and_anomalies(self):
        base = datetime(2011, 12, 1, 10, 0, 0)
        records = [
            # 10 normal baskets containing A and B together (plus fee code POST which must be excluded)
            *[
                item
                for i in range(1, 11)
                for item in [
                    (f'INV{i}', datetime(2011, 11, i, 10, 0, 0), '10001', 'ITEM A', f'C{i}', 'United Kingdom', 2, Decimal('10.00'), 'SALE'),
                    (f'INV{i}', datetime(2011, 11, i, 10, 0, 0), '10002', 'ITEM B', f'C{i}', 'United Kingdom', 1, Decimal('15.00'), 'SALE'),
                    (f'INV{i}', datetime(2011, 11, i, 10, 0, 0), 'POST', 'POSTAGE', f'C{i}', 'United Kingdom', 1, Decimal('5.00'), 'SALE'),
                ]
            ],
            # Extra baskets with only C to lower support of A/B below 1.0 so lift > 1.0
            *[
                (f'INV_C{i}', datetime(2011, 10, i, 10, 0, 0), '10003', 'ITEM C', f'C{i}', 'France', 1, Decimal('12.00'), 'SALE')
                for i in range(1, 11)
            ],
            # One massive anomaly sale invoice
            ('INV_HUGE', base, '10001', 'ITEM A', 'C1', 'United Kingdom', 1000, Decimal('50000.00'), 'SALE'),
            # Several small cancellations + one huge cancellation
            ('C1', base, '10001', 'ITEM A', 'C2', 'United Kingdom', -1, Decimal('-10.00'), 'RETURN_CANCELLATION'),
            ('C2', base, '10001', 'ITEM A', 'C3', 'United Kingdom', -1, Decimal('-12.00'), 'RETURN_CANCELLATION'),
            ('C3', base, '10001', 'ITEM A', 'C4', 'United Kingdom', -1, Decimal('-11.00'), 'RETURN_CANCELLATION'),
            ('C4', base, '10001', 'ITEM A', 'C5', 'United Kingdom', -1, Decimal('-10.50'), 'RETURN_CANCELLATION'),
            ('C5', base, '10001', 'ITEM A', 'C6', 'United Kingdom', -1, Decimal('-11.50'), 'RETURN_CANCELLATION'),
            ('C6', base, '10001', 'ITEM A', 'C7', 'United Kingdom', -1, Decimal('-10.00'), 'RETURN_CANCELLATION'),
            ('C7', base, '10001', 'ITEM A', 'C8', 'United Kingdom', -1, Decimal('-10.00'), 'RETURN_CANCELLATION'),
            ('C8', base, '10001', 'ITEM A', 'C9', 'United Kingdom', -1, Decimal('-10.00'), 'RETURN_CANCELLATION'),
            ('C9', base, '10001', 'ITEM A', 'C10', 'United Kingdom', -1, Decimal('-10.00'), 'RETURN_CANCELLATION'),
            ('C_HUGE', base, '10001', 'ITEM A', 'C1', 'United Kingdom', -1000, Decimal('-50000.00'), 'RETURN_CANCELLATION'),
        ]

        res = run_mining(records, min_support=0.1, min_confidence=0.5, z_threshold=2.5)
        self.assertEqual(res['rows_processed'], len(records))
        # RFM: 10 known customers, C1 is top monetary
        self.assertEqual(len(res['rfm_rows']), 10)
        self.assertEqual(res['rfm_rows'][0]['customer_id'], 'C1')
        # Market Basket: POST excluded, rule 10001 <-> 10002 found with lift > 1
        codes_in_rules = {r['antecedent_code'] for r in res['basket_rules']} | {r['consequent_code'] for r in res['basket_rules']}
        self.assertNotIn('POST', codes_in_rules)
        self.assertIn('10001', codes_in_rules)
        self.assertIn('10002', codes_in_rules)
        # Anomalies: INV_HUGE and C_HUGE flagged
        flagged_invs = {a['invoice_no'] for a in res['anomalies']}
        self.assertIn('INV_HUGE', flagged_invs)
        self.assertIn('C_HUGE', flagged_invs)


if __name__ == '__main__':
    unittest.main()
