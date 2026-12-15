# Báo cáo Phân tích Dữ liệu theo Mô hình Tháp Tri thức (DIKW / BI Pyramid)

Tài liệu này rà soát và hệ thống hóa toàn bộ năng lực phân tích dữ liệu của dự án **Online Retail II Data Warehouse** theo chuỗi giá trị 4 tầng:

> **Tầng 1: Ứng dụng tác nghiệp (Data)** → **Tầng 2: Phân tích OLAP trên Data Warehouse (Information)** → **Tầng 3: Khám phá thông tin, Khai phá dữ liệu & Phân tích giả định What-if (Knowledge)** → **Tầng 4: Ra quyết định (Decisions)**

```mermaid
flowchart TB
    D["Tầng 4 · RA QUYẾT ĐỊNH (Decisions)<br/>Tối ưu vận hành, giữ chân VIP, kiểm soát hủy đơn, mở rộng thị trường EU"]
    K["Tầng 3 · TRI THỨC (Knowledge)<br/>Data Mining (RFM, Giỏ hàng, Bất thường) & Kịch bản giả định What-if"]
    I["Tầng 2 · THÔNG TIN (Information)<br/>Data Warehouse (Star Schema), OLAP (SQL Q1–Q5, KPI) & Dashboard Power BI"]
    A["Tầng 1 · DỮ LIỆU TÁC NGHIỆP (Data)<br/>Nguồn giao dịch Online Retail II (XLSX) → Streaming ETL → Staging & Kiểm lỗi"]

    A --> I --> K --> D
```

---

## Đánh giá nhanh mức độ trưởng thành hiện tại của dự án

| Tầng trong tháp | Trạng thái hiện tại | Thành phần đã có trong dự án | Khoảng trống cần bổ sung |
|---|---|---|---|
| **1. Dữ liệu tác nghiệp (Data)** | Hoàn thiện | Streaming XLSX ([`etl/extract.py`](../etl/extract.py)), làm sạch/phân loại ([`etl/clean.py`](../etl/clean.py), [`etl/classify.py`](../etl/classify.py)), `staging.*`, đối chiếu Decimal ([`etl/reconcile.py`](../etl/reconcile.py)) | Chuẩn hóa hoa/thường `stock_code`, xác nhận ngày tải nguồn, bổ sung cơ chế thu thập `Customer ID` từ nguồn |
| **2. OLAP trên DW (Information)** | Hoàn thiện | Star Schema ([`sql/03_dw.sql`](../sql/03_dw.sql)), truy vấn phân tích ([`sql/04_analysis_queries.sql`](../sql/04_analysis_queries.sql)), Power BI ([`powerbi/retail.pbix`](../powerbi/retail.pbix), [`measures.dax`](../powerbi/measures.dax)) | Khắc phục gộp nhóm hoa/thường `stock_code` trên Power BI (dùng `product_key`), đo benchmark 5 lần trên DB dịch vụ |
| **3. Khai phá & What-if (Knowledge)** | Đã triển khai | Pipeline Data Mining ([`analysis/mining.py`](mining.py)) xuất RFM, Market Basket, Anomaly Detection vào [`analysis/results/`](results/mining_summary.json) (hỗ trợ ghi schema `analytics` trong PostgreSQL); bộ measure What-if trong [`powerbi/measures.dax`](../powerbi/measures.dax) | Gắn 3 tham số What-if vào trang mới trong `retail.pbix`; bổ sung dự báo chuỗi thời gian (Prophet/SARIMA) |
| **4. Ra quyết định (Decisions)** | Chưa hệ thống hóa | Các phát hiện mới dừng ở mức báo cáo mô tả trong [`BAO_CAO_TRIEN_KHAI.md`](../docs/report/BAO_CAO_TRIEN_KHAI.md) | Chuyển hóa insight thành danh mục quyết định có KPI mục tiêu, chủ sở hữu và ngưỡng cảnh báo |

---

## Tầng 1 · Ứng dụng tác nghiệp & Thu thập dữ liệu (Data)

### 1.1. Nguồn dữ liệu tác nghiệp
- **Nguồn chuẩn:** `data/raw/online-retail-ii.xlsx` (SHA-256: `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`), ghi nhận giao dịch bán lẻ trực tuyến từ **01/12/2009 07:45:00** đến **09/12/2011 12:50:00** qua 2 sheet (`Year 2009-2010` và `Year 2010-2011`).
- **Quy mô dữ liệu thô:** **1.067.371** dòng đọc vào (525.461 dòng ở sheet 1; 541.910 dòng ở sheet 2).

### 1.2. Chất lượng dữ liệu & Xử lý ở tầng Staging
Pipeline ETL nạp dữ liệu theo từng sheet trong một transaction độc lập vào `staging.raw_online_retail`, ghi nhật ký vào `staging.etl_batch` và tách dòng lỗi vào `staging.etl_error`:

| Chỉ số chất lượng dữ liệu | Số lượng | Tỷ lệ / Ghi chú |
|---|---:|---|
| Tổng dòng đọc từ nguồn | 1.067.371 | 100% |
| Dòng hợp lệ nạp vào DW | 1.061.163 | 99,42% (521.770 ở batch 1 + 539.393 ở batch 2) |
| Dòng bị loại (`etl_error`) | 6.208 | 0,58%: gồm **6.207** dòng `NON_POSITIVE_PRICE` và **1** dòng `CANCELLATION_POSITIVE_QUANTITY` |
| Dòng thiếu mã khách (`Customer ID` rỗng) | 243.007 nguồn / 236.870 trong fact | **22,32%** số dòng fact được gán về `customer_key = 0` |
| Dòng thiếu mô tả sản phẩm sau trim | 4.382 | Dùng mô tả không trống mới nhất hoặc `Unknown product` |
| Dòng trùng nghiệp vụ hoàn toàn | 34.335 | **Giữ nguyên** vì là bản ghi giao dịch độc lập; chống trùng nạp bằng `(source_file_id, source_row_id)` |

### 1.3. Rủi ro dữ liệu tác nghiệp cần lưu ý
1. **Điểm mù định danh khách hàng (22,32% dòng fact):** Thiếu `Customer ID` làm giảm độ bao phủ khi phân tích hành vi giữ chân (retention) và vòng đời khách hàng (CLV).
2. **Mã không phải hàng hóa lẫn trong `StockCode`:** Các mã phí/thủ công (`M` - Manual, `DOT` - DOTCOM POSTAGE, `POST` - POSTAGE, `D`, `C2`) được giữ nguyên để đối chiếu tài chính, nhưng sẽ làm sai lệch xếp hạng sản phẩm vật lý nếu không tách cờ phân loại ở tầng phân tích.
3. **Không đồng nhất hoa/thường ở `StockCode`:** Tồn tại các cặp như `85099B`/`85099b`, `85123A`/`85123a`, `M`/`m`. PostgreSQL phân biệt hoa/thường nhưng Power BI mặc định gộp chung.

---

## Tầng 2 · Phân tích OLAP trên Data Warehouse (Information)

### 2.1. Kiến trúc mô hình đa chiều (Star Schema)
Kho dữ liệu `dw` ([`sql/03_dw.sql`](../sql/03_dw.sql)) tổ chức theo mô hình sao gồm:
- **1 bảng Fact:** `dw.fact_sales` (1.061.163 dòng, 14 cột, lưu `quantity`, `unit_price numeric(12,4)`, `line_amount numeric(14,4)`, `transaction_type`, ràng buộc `line_amount = quantity * unit_price`, 0 dòng mồ côi).
- **4 bảng Dimension:** `dw.dim_date` (Ngày/Tháng/Quý/Năm), `dw.dim_product` (Sản phẩm, giữ mô tả mới nhất), `dw.dim_customer` (Khách hàng, có bản ghi `0` cho khách chưa định danh), `dw.dim_country` (43 quốc gia/vùng).

### 2.2. Các phép phân tích OLAP đã triển khai (SQL & Power BI)
Dựa trên kết quả truy vấn thực tế trong [`docs/results/retail_dwh_sql.json`](../docs/results/retail_dwh_sql.json) và [`sql/04_analysis_queries.sql`](../sql/04_analysis_queries.sql):

#### A. Chỉ tiêu tổng quan (KPI toàn kỳ)
| Chỉ tiêu | Giá trị (PostgreSQL) | Ý nghĩa thông tin |
|---|---:|---|
| Doanh thu bán hàng (`SALE`) | **20.972.594,57 GBP** | 1.041.670 dòng giao dịch bán |
| Giá trị hủy & điều chỉnh âm | **1.527.041,43 GBP** | 19.493 dòng `RETURN_CANCELLATION` (`ADJUSTMENT = 0`), tương đương **7,28%** doanh thu bán |
| Doanh thu sau điều chỉnh | **19.445.553,14 GBP** | Doanh thu ròng sau trừ hủy/điều chỉnh |
| Số hóa đơn bán phân biệt | **40.077** | Trung bình ~1.603 hóa đơn/tháng |
| Giá trị bình quân mỗi hóa đơn (AOV) | **523,31 GBP** | Đặc trưng cao của mô hình bán buôn (B2B/wholesale) |
| Khách hàng có mã từng mua | **5.878** | Chưa tính nhóm khách vãng lai (`customer_key = 0`) |

#### B. Phân tích đa chiều (Slice, Dice, Roll-up, Drill-down)
1. **Theo chiều Thời gian (Q1, Q5 & Cửa sổ tháng 12):**
   - **Tính mùa vụ cực mạnh:** Ba tháng cao điểm **Tháng 9–11** chiếm tới **39,38%** (năm 2010) và **40,45%** (năm 2011) tổng doanh thu 11 tháng đầu năm. Đỉnh cao nhất rơi vào **Tháng 11/2011** (**1.509.496,33 GBP**) và **Tháng 11/2010** (**1.470.272,48 GBP**).
   - **Tăng trưởng YoY chậm lại:** Tổng doanh thu 11 tháng đầu năm 2011 đạt **9.204.145,72 GBP**, chỉ tăng **+1,80%** so với cùng kỳ 2010 (**9.041.353,61 GBP**). Riêng cửa sổ so sánh công bằng **01–09/12**, doanh thu giảm **-27,22%** từ **877.705,30 GBP** (2010) xuống **638.810,68 GBP** (2011).
   - **Đột biến hủy đơn sau mùa cao điểm:** Tỷ lệ hủy/bán bình quân toàn kỳ là **7,28%**, nhưng vọt lên **10,78%** (12/2010), **19,00%** (01/2011 — 131.364,30 GBP) và đặc biệt **32,11%** trong 9 ngày đầu tháng 12/2011 (**205.124,67 GBP**).
2. **Theo chiều Địa lý (Q2):**
   - **Phụ thuộc nặng vào thị trường nội địa:** United Kingdom chiếm **85,21%** (**17.870.977,78 GBP**).
   - **Tập trung cao ở nhóm xuất khẩu:** 42 thị trường ngoài UK đóng góp **14,79%** (**3.101.616,79 GBP**), trong đó riêng 4 thị trường châu Âu dẫn đầu (**EIRE** 664.431,78 GBP, **Netherlands** 554.232,34 GBP, **Germany** 431.262,46 GBP, **France** 356.944,60 GBP) đã chiếm **64,70%** doanh thu quốc tế (**9,57%** toàn kho).
3. **Theo chiều Sản phẩm & Khách hàng (Q3, Q4):**
   - **Top 10 sản phẩm:** Tổng đạt **2.155.085,04 GBP**, nhưng **36,70%** (**790.971,18 GBP**) đến từ 3 mã phí/thủ công (`M`, `DOT`, `POST`). Sản phẩm vật lý dẫn đầu là `22423` (*REGENCY CAKESTAND 3 TIER*, **344.563,25 GBP**), `85123A` (*CREAM HANGING HEART T-LIGHT HOLDER*, **263.109,67 GBP**) và `85099B` (*JUMBO BAG RED RETROSPOT*, **183.454,83 GBP**).
   - **Top 10 khách hàng có mã:** Đóng góp **2.826.476,26 GBP**, chiếm **13,48%** tổng doanh thu bán toàn công ty dù chỉ chiếm **0,17%** số khách hàng có mã (10/5.878). Riêng 2 khách hàng lớn nhất (`18102`: 608.821,65 GBP và `14646`: 528.602,52 GBP) chiếm **5,42%** tổng doanh thu.

---

## Tầng 3 · Khám phá thông tin, Khai phá dữ liệu & Phân tích What-if (Knowledge)

Module [`analysis/mining.py`](mining.py) đã được triển khai bằng Python thuần (tương thích hoàn toàn với kiến trúc gọn nhẹ của dự án, không cần cài thêm thư viện ngoài), hỗ trợ chạy trực tiếp trên PostgreSQL DW (`--source-mode db`, tùy chọn `--write-db` để ghi vào schema `analytics`) hoặc chạy trực tiếp trên file nguồn (`--source-mode xlsx`). Kết quả thực thi trên toàn bộ **1.061.163** dòng hợp lệ được lưu tại [`analysis/results/mining_summary.json`](results/mining_summary.json) cùng 3 file CSV chi tiết (`rfm_segments.csv`, `market_basket_rules.csv`, `anomaly_invoices.csv`).

### 3.1. Kết quả Khai phá dữ liệu thực tế (Data Mining)

#### A. Phân khúc khách hàng RFM (`snapshot_date = 2011-12-10`, 5.878 khách hàng có mã)
| Phân khúc (Segment) | Số khách | Tỷ lệ khách | Doanh thu (GBP) | Tỷ trọng doanh thu | Recency TB (ngày) | Frequency TB (đơn) | Monetary TB (GBP) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Champions** | 1.292 | 21,98% | 12.087.432,74 | **68,12%** | 19,7 | 17,1 | 9.355,60 |
| **Loyal Customers** | 1.410 | 23,99% | 2.753.643,30 | **15,52%** | 71,2 | 5,4 | 1.952,94 |
| **At Risk** | 1.074 | 18,27% | 1.975.114,27 | **11,13%** | 379,5 | 4,2 | 1.839,03 |
| **Hibernating / Lost** | 1.278 | 21,74% | 328.508,19 | 1,85% | 467,1 | 1,2 | 257,05 |
| **Big Spenders** | 55 | 0,94% | 278.863,68 | 1,57% | 63,6 | 1,7 | 5.070,25 |
| **New / Promising** | 417 | 7,09% | 180.354,27 | 1,02% | 28,3 | 1,4 | 432,50 |
| **Need Attention** | 352 | 5,99% | 139.512,72 | 0,79% | 106,9 | 1,3 | 396,34 |

- **Tri thức rút ra:** Nhóm **Champions** (21,98% khách) tạo tới **68,12%** doanh thu nhóm có mã (chuẩn quy luật Pareto). Đặc biệt, nhóm **At Risk** có 1.074 khách từng chi gần **1,98 triệu GBP** nhưng đã trung bình hơn 1 năm (379,5 ngày) chưa quay lại — đây là tệp ưu tiên số 1 cho chiến dịch tái kích hoạt (Win-back). Nhóm **Big Spenders** (55 khách, chi bình quân 5.070 GBP chỉ sau 1,7 đơn) có tiềm năng lớn để nâng hạng lên Champions.

#### B. Phân tích giỏ hàng (Market Basket Analysis)
Chạy trên **39.519** giỏ hàng vật lý (đã loại các mã phí/thủ công `M`, `DOT`, `POST`, `D`, `C2`, `BANK CHARGES`...) với `min_support = 1%` (≥ 396 hóa đơn) và `min_confidence = 30%`, tìm thấy **706** mặt hàng phổ biến và **522** luật kết hợp:

| Mặt hàng mua trước (Antecedent) | Mặt hàng mua kèm (Consequent) | Số đơn cùng mua | Support | Confidence | Lift |
|---|---|---:|---:|---:|---:|
| `22746` POPPY'S PLAYHOUSE LIVINGROOM | `22745` POPPY'S PLAYHOUSE BEDROOM | 461 | 1,17% | **81,74%** | **45,95** |
| `22746` POPPY'S PLAYHOUSE LIVINGROOM | `22748` POPPY'S PLAYHOUSE KITCHEN | 474 | 1,20% | **84,04%** | **44,76** |
| `22745` POPPY'S PLAYHOUSE BEDROOM | `22748` POPPY'S PLAYHOUSE KITCHEN | 557 | 1,41% | **79,23%** | **42,20** |
| `84596F` SMALL MARSHMALLOWS PINK BOWL | `84596B` SMALL DOLLY MIX DESIGN ORANGE BOWL | 457 | 1,16% | **76,17%** | **41,52** |
| `22579` WOODEN TREE CHRISTMAS SCANDINAVIAN | `22578` WOODEN STAR CHRISTMAS SCANDINAVIAN | 437 | 1,11% | **79,02%** | **40,66** |

- **Tri thức rút ra:** Khách mua buôn có xu hướng mua theo trọn bộ sưu tập (bộ đồ chơi *Poppy's Playhouse*, bộ bát *Dolly Mix/Marshmallows*, bộ trang trí Giáng sinh *Wooden Scandinavian*) với độ nâng (**Lift > 40**) và xác suất mua kèm **76%–84%**. Đây là cơ sở trực tiếp để đóng gói combo (bundle) tăng AOV.

#### C. Phát hiện bất thường (Anomaly Detection, ngưỡng `Z >= 3.0`)
Phát hiện **323** hóa đơn bán bất thường (`cutoff = 5.075,42 GBP`) trên 40.077 đơn bán và **28** hóa đơn hủy bất thường (`cutoff = 7.071,49 GBP`) trên 8.291 đơn hủy. **Phát hiện quan trọng nhất:** 3 cặp đơn "đặt nhầm – hủy ngay trong vài phút" giải mã hoàn toàn các đỉnh hủy bất thường trong năm 2011:

| Cặp hóa đơn (Bán → Hủy) | Khách hàng | Thời gian bán → hủy (chênh lệch) | Giá trị (GBP) | Z-score (Bán / Hủy) | Tác động |
|---|---|---|---:|---:|---|
| `581483` → `C581484` | `16446` (UK) | `2011-12-09 09:15` → `09:27` (**12 phút**) | **168.469,60** | 110,68 / 73,30 | Chiếm **82,1%** tổng giá trị hủy 12/2011; đẩy `16446` và mã `23843` vào Top 10 |
| `541431` → `C541433` | `12346` (UK) | `2011-01-18 10:01` → `10:17` (**16 phút**) | **77.183,60** | 50,52 / 33,54 | Chiếm **58,8%** tổng giá trị hủy 01/2011 |
| `556444` → `C556445` | `15098` (UK) | `2011-06-10 15:28` → `15:31` (**3 phút**) | **38.970,00** | 25,34 / 16,89 | Chiếm **55,2%** tổng giá trị hủy 06/2011 |

- Ngoài ra, phát hiện **4 hóa đơn bán cực lớn** (`45.332`–`52.941 GBP`, 99–115 dòng/đơn: `574941`, `576365`, `533027`, `531516`) rơi vào tháng 11/2010 và 11/2011 nhưng đều mang `customer_id = UNKNOWN` — cần kiểm tra lại quy trình gán mã khách cho đơn sỉ lớn mùa cao điểm.

```bash
# Chạy Data Mining trực tiếp trên PostgreSQL DW (và ghi kết quả vào schema analytics)
python -m analysis.mining --source-mode db --write-db

# Hoặc chạy trực tiếp trên file Excel nguồn (không cần database)
python -m analysis.mining --source-mode xlsx
```

### 3.2. Phân tích giả định (What-if Analysis)
Dựa trên số liệu nền từ PostgreSQL (**Doanh thu bán:** `20.972.594,57 GBP` | **Hủy/điều chỉnh:** `1.527.041,43 GBP` | **Doanh thu sau điều chỉnh:** `19.445.553,14 GBP`), bảng dưới đây lượng hóa tác động của 4 kịch bản giả định:

| Kịch bản What-if | Giả định thay đổi | Tác động tài chính ước tính | Doanh thu sau điều chỉnh mới (ước tính) |
|---|---|---:|---:|
| **Kịch bản 1 · Kiểm soát hủy đơn** | Giảm 25% giá trị hủy/điều chỉnh (tỷ lệ hủy từ **7,28%** xuống **5,46%**) nhờ xác nhận đơn lớn & kiểm soát tồn kho mùa cao điểm | **+381.760,36 GBP** | **19.827.313,50 GBP** (+1,96%) |
| **Kịch bản 2 · Mở rộng nhóm EU trọng điểm** | Tăng trưởng **+20%** doanh thu tại 4 thị trường EU ngoài UK (`EIRE`, `Netherlands`, `Germany`, `France` — nền `2.006.871,18 GBP`) | **+401.374,24 GBP** | **19.846.927,38 GBP** (+2,06%) |
| **Kịch bản 3 · Tăng AOV qua Cross-sell** | Tăng giá trị trung bình hóa đơn (AOV) thêm **+5%** (từ `523,31` lên `549,47 GBP`) trên cùng 40.077 hóa đơn nhờ gói combo từ Market Basket | **+1.048.629,73 GBP** | **20.494.182,87 GBP** (+5,39%) |
| **Kịch bản 4 · Stress-test mất khách VIP** | Rủi ro rời bỏ của **2 khách hàng lớn nhất** (`18102` và `14646`) | **-1.137.424,17 GBP** (-5,42% doanh thu bán) | **18.308.128,97 GBP** (-5,85%) |

> **Đã bổ sung DAX What-if:** Các measure mô phỏng (`Cancel Rate %`, `EU Core 4 Sales`, `Top 2 VIP Sales`, `What-If Cancel Reduction Impact`, `What-If EU Growth Impact`, `What-If AOV Lift Impact`, `What-If Projected Adjusted Revenue`, `What-If Delta vs Baseline`, `What-If Stress Test Lose Top 2 VIP`) đã được thêm sẵn vào [`powerbi/measures.dax`](../powerbi/measures.dax). Trong Power BI Desktop, chỉ cần tạo 3 Numeric Range Parameters (`Param Cancel Reduction %`, `Param EU Growth %`, `Param AOV Lift %`) để kéo thanh trượt mô phỏng theo thời gian thực.

---

## Tầng 4 · Ra quyết định (Decisions)

Từ tri thức và định lượng What-if ở Tầng 3, đề xuất **5 nhóm quyết định hành động** ưu tiên theo mức độ tác động:

| # | Quyết định chiến lược / vận hành | Căn cứ từ dữ liệu & tri thức | KPI theo dõi trên DW / Power BI |
|---|---|---|---|
| **1** | **Thiết lập chương trình chăm sóc & giữ chân khách hàng VIP (Key Account Management)** | Top 10 khách hàng chiếm **13,48%** doanh thu; mất 2 khách đầu bảng làm hụt ngay **1,14 triệu GBP** (-5,42%). | Tần suất đặt hàng & Recency của Top 50 khách (RFM), tỷ lệ giữ chân nhóm VIP theo quý. |
| **2** | **Siết quy trình duyệt đơn lớn & hậu mãi mùa cao điểm (Tháng 11–01)** | Tỷ lệ hủy bình quân **7,28%**, nhưng tăng vọt lên **19,00%** (01/2011) và **32,11%** (12/2011). Giảm 25% giá trị hủy mang lại **+381,8 nghìn GBP** doanh thu ròng. | Tỷ lệ `Cancel Adjust Amount / Sales Revenue` theo tháng, cảnh báo đơn hủy > 5.000 GBP. |
| **3** | **Tập trung ngân sách mở rộng quốc tế vào cụm 4 nước EU dẫn đầu** | 4 nước (`EIRE`, `Netherlands`, `Germany`, `France`) chiếm **64,70%** doanh thu ngoài UK; tăng trưởng +20% tại cụm này mang lại **+401,4 nghìn GBP** và giảm phụ thuộc vào UK (hiện 85,21%). | Tỷ trọng doanh thu Non-UK, tăng trưởng YoY theo từng thị trường mục tiêu. |
| **4** | **Triển khai bán kèm (Cross-sell/Bundle) & chuẩn bị tồn kho trước Q4** | Tháng 9–11 chiếm **~40%** doanh thu cả năm; tăng 5% AOV nhờ combo sản phẩm vật lý chủ lực (`22423`, `85123A`, `85099B`, `47566`) tạo dư địa lớn nhất (**+1,05 triệu GBP**). | `Avg Invoice Value` (mục tiêu từ 523 GBP lên 550 GBP), tỷ lệ hết hàng nhóm Top 50 SKU vật lý. |
| **5** | **Nâng cấp quản trị dữ liệu nguồn & tách lớp sản phẩm vật lý vs. phí** | **22,32%** dòng fact thiếu `Customer ID`; **36,70%** doanh thu Top 10 `stock_code` là mã phí/thủ công (`M`, `DOT`, `POST`); lỗi gộp hoa/thường `stock_code` trên Power BI. | Giảm tỷ lệ `Rows Unknown Customer` xuống < 5%; thêm cột `is_fee_or_manual` trong `dim_product`; dùng `product_key` khi xếp hạng trên Power BI. |

---

## Lộ trình nâng cấp đề xuất (từ Tầng 2 lên Tầng 3–4)

1. **Hoàn thiện Tầng 1–2 (ngắn hạn):**
   - Thêm thuộc tính phân loại `item_category` (`MERCHANDISE` vs `FEE_OR_MANUAL`) trong `dw.dim_product` để tách doanh thu hàng hóa khỏi phí vận chuyển/điều chỉnh thủ công.
   - Chuyển xếp hạng sản phẩm trên Power BI sang `dim_product[product_key]` để khớp 100% với Q3 trên PostgreSQL.
   - Chạy `python -m etl.benchmark` và kiểm tra nạp lại (`rows_inserted = 0`) trên database dịch vụ `retail_dwh`.
2. **Xây dựng Tầng 3 (trung hạn):**
   - Tạo thư mục/script Python đọc trực tiếp từ `dw.fact_sales` và `dw.dim_*` để xuất bảng phân khúc **RFM**, **luật kết hợp giỏ hàng**, và **danh sách đơn hủy bất thường** ngược lại vào schema `analytics` (hoặc `dw`) trong PostgreSQL.
   - Thêm trang **What-if Simulation** vào [`powerbi/retail.pbix`](../powerbi/retail.pbix) với các tham số: *% Giảm tỷ lệ hủy*, *% Tăng trưởng EU*, *% Tăng AOV*.
3. **Vận hành Tầng 4 (dài hạn):**
   - Thiết lập lịch nạp định kỳ và ngưỡng cảnh báo tự động (ví dụ: tỷ lệ hủy theo tuần > 10%, hoặc khách hàng Top 20 quá 45 ngày chưa phát sinh đơn mới).
