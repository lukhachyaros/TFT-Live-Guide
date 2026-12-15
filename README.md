# TFT Live Guide — Set 19: Prismatic Tour (Patch 19.1c)

Công cụ gợi ý đội hình **Đấu Trường Chân Lý (Teamfight Tactics)** theo tình huống thực tế trong trận cho **Mùa 19 – Prismatic Tour (Patch 19.1c)**. Ứng dụng tổng hợp dữ liệu đội hình meta trực tiếp từ 4 nguồn uy tín (**MetaTFT**, **OP.GG**, **TFTAcademy**, **TFTactics**), kết hợp danh mục tướng/tộc hệ/trang bị/lõi nâng cấp chuẩn Riot Data Dragon (`16.24.1`) và toàn bộ biểu tượng `.webp` lưu trữ nội bộ.

> **Truy cập nhanh:** https://lukhachyaros.github.io/TFT-Live-Guide/

---

## Giao diện thực tế (Screenshots)

### Giao diện Desktop 3 Panel (`1440×900`)

![Giao diện Desktop 3 Panel — TFT Live Guide Set 19 (19.1c)](docs/screenshots/desktop-dashboard.png)

*Panel 1 hỗ trợ tìm tướng tiếng Việt không dấu, lọc giá/tộc hệ và theo dõi mốc kích hoạt; Panel 2 cung cấp bàn cờ Hex 4×7 kéo-thả mượt kèm cảnh báo vượt giới hạn cấp độ và chế độ Lắp thử; Panel 3 hiển thị đội hình gợi ý sắp xếp theo Win Rate đa nguồn.*

### Chi tiết đội hình & Lộ trình lên cấp

![Chi tiết đội hình, trang bị cốt lõi và lộ trình lên cấp](docs/screenshots/comp-detail-modal.png)

### Giao diện Responsive (Tablet & Mobile)

| Tablet (`900×800` — 2 cột) | Mobile (`390×844` — Tab điều hướng) |
| :---: | :---: |
| ![Giao diện Tablet 2 cột](docs/screenshots/tablet-layout.png) | ![Giao diện Mobile dạng Tab](docs/screenshots/mobile-layout.png) |

---

## Kiến trúc hệ thống

```text
TFT-Live-Guide/
├── app/
│   ├── main.py              # FastAPI API, CORS chặt chẽ, lifespan warm-up, mount /static & /
│   ├── config.py            # Settings đọc từ biến môi trường (os.getenv), không hard-code secret
│   ├── logging_config.py    # Structured JSON formatter cho Python logging
│   ├── schemas.py           # Pydantic v2 models cho API & domain contracts
│   ├── static_data.py       # StaticCatalog Set 19 (94 tướng, 50 tộc hệ, 176 trang bị, 367 lõi)
│   ├── http_client.py       # PoliteHttpClient: User-Agent, rate limit 1.0s/host, retry/backoff
│   ├── merger.py            # Gộp đội hình đa nguồn, khử trùng lặp Jaccard, chuẩn hóa chỉ số
│   ├── sources.py           # CompsPipeline + TTLStore (30 phút), snapshot nguyên tử & fallback
│   ├── suggest.py           # Bộ chấm điểm gợi ý đội hình (match_score 0..100 + lý do tiếng Việt)
│   ├── player.py            # Check thông số Riot#ID (OP.GG + MetaTFT), phân tích lịch sử & AI Coach
│   └── adapters/            # Adapter chuẩn hóa 4 nguồn Set 19 (metatft, opgg, tftacademy, tftactics)
├── scripts/
│   ├── fetch_assets.py      # Tải & chuyển đổi toàn bộ icon sang WebP nội bộ (96x96, 48x48, 64x64)
│   ├── verify_assets.py     # Kiểm tra toàn vẹn static_set19.json, comps & 100% file WebP nội bộ
│   └── build_data.py        # Sinh gói dữ liệu offline trong web/data/ từ snapshot Set 19
├── web/
│   ├── index.html           # Giao diện 3 ô chuẩn Game Dashboard Dark Theme (WCAG AA)
│   ├── tft-live-guide.html  # Bản đồng bộ phục vụ đường dẫn /tft-live-guide.html
│   ├── styles.css           # Design tokens, responsive Desktop/Tablet/Mobile, tương phản >= 4.5:1
│   ├── app.js               # Vanilla ES2022 JS: tìm không dấu, kéo thả 4x7 Pointer Events, modal chi tiết
│   ├── static/assets/       # Biểu tượng WebP nội bộ (champions, traits, items)
│   └── data/                # Dữ liệu JSON tĩnh sinh bởi scripts/build_data.py
├── data/
│   ├── comps.json           # Snapshot đội hình Set 19 dự phòng theo dõi trong repo
│   └── snapshots/           # Cache snapshot nguyên tử runtime (static_set19.json, comps_set19.json)
├── docs/
│   ├── source_audit.md      # Báo cáo kiểm tra robots.txt, endpoint & cấu trúc 4 nguồn dữ liệu
│   └── screenshots/         # Ảnh chụp giao diện Desktop, Modal, Tablet & Mobile
├── tests/                   # Kiểm thử backend, toàn vẹn asset và WCAG AA
├── .env.example             # Mẫu biến môi trường
├── Dockerfile               # Image Python 3.12-slim chạy bằng user non-root
└── requirements.txt         # Phụ thuộc Python (fastapi, uvicorn, httpx, Pillow)
```

---

## Công thức tổng hợp dữ liệu & chấm điểm gợi ý

### 1. Gộp đội hình đa nguồn (`app/merger.py`)

- **Khử trùng lặp đội hình (Deduplication):** Hai đội hình từ các nguồn khác nhau được gộp thành một cụm khi hệ số tương đồng Jaccard trên tập `champions` chuẩn hóa đạt $\ge 0.60$, hoặc $\ge 0.50$ nếu có chung tướng chủ lực cầm trang bị cốt lõi.
- **Tổng hợp thống kê có trọng số (khi có ít nhất 1 nguồn cung cấp telemetry như MetaTFT / OP.GG):**
  Với trọng số $w_i = \max(\text{pick\_rate}_i,\; 0.1)$:
  $$\text{win\_rate} = \frac{\sum w_i \cdot \text{win\_rate}_i}{\sum w_i}, \qquad \text{avg\_placement} = \frac{\sum w_i \cdot \text{avg\_placement}_i}{\sum w_i}, \qquad \text{pick\_rate} = \overline{\text{pick\_rate}_i}$$
  Tỷ lệ vào Top 4 (`top4_rate`) cũng được tính trung bình có trọng số $w_i$ trên các nguồn có `top4_rate`.
- **Hiệu chỉnh đội hình từ Tierlist thuần túy (TFTAcademy / TFTactics):** Nếu một đội hình chưa xuất hiện trong nguồn có số liệu trận đấu, hệ thống suy ra bộ chỉ số nền theo **trung vị (median)** của các đội hình cùng bậc (`S+`, `S`, `A`, `B`, `C`) trên patch `19.1c` hiện tại và ghi rõ trong `stats_formula`.

### 2. Chấm điểm phù hợp theo bàn cờ (`app/suggest.py`)

Điểm phù hợp `match_score` (thang `0–100`) đánh giá tình trạng hiện tại (`champions`, `items`, `augments`, `level`) theo 4 thành phần:

| Thành phần | Trọng số | Cách tính |
| --- | --- | --- |
| **Tướng cốt lõi** | **45%** | Mỗi tướng trong đội hình có trọng số `2.0` nếu nằm trong `core_items` (chủ lực/chống chịu chính), ngược lại `1.0`. |
| **Tộc / Hệ kích hoạt** | **20%** | So khớp các tộc hệ đang kích hoạt (đủ mốc) và đang kích hoạt một phần trên bàn cờ với tộc hệ kích hoạt của đội hình. |
| **Cấp độ & Tỷ lệ cửa hàng** | **15%** | So sánh cấp độ hiện tại (`Level 3..10`) với bảng tỷ lệ ra tướng chính thức của TFT và ngưỡng giá vàng chủ lực (Reroll 1–2 vàng ở Lv 5–6, Reroll 3 vàng ở Lv 7, Fast-8 4 vàng ở Lv 8, Fast-9 5 vàng ở Lv 9–10). |
| **Trang bị, Lõi & Xoay bài** | **20%** | Tối đa `10` điểm khớp trang bị hoàn chỉnh / mảnh ghép trong `core_items`; `5` điểm khớp `augments_suggested`; `5` điểm độ dễ xoay bài (thiếu tướng cốt lõi $\le 2$ vàng, trùng tộc hệ, hoặc có `early_champions` giữ máu). |

- **Phân mức khớp (`match_level`):**
  - `high`: `match_score >= 55`
  - `medium`: `25 <= match_score < 55`
  - `low`: `0 < match_score < 25`
  - `none`: `match_score == 0`
- **Thứ tự hiển thị:** Kết quả luôn sắp xếp theo **`win_rate` giảm dần** (phá vỡ thế hòa theo `match_score` giảm dần, rồi `avg_placement` tăng dần).

---

## Biến môi trường (`.env.example`)

| Biến môi trường | Mặc định | Mô tả |
| --- | --- | --- |
| `TFT_SET` | `19` | Mùa TFT mục tiêu (Set 19 – Prismatic Tour) |
| `TFT_PATCH` | `19.1c` | Phiên bản patch hiển thị và đối soát dữ liệu |
| `CACHE_TTL_SECONDS` | `1800` | Thời gian cache danh sách đội hình (giây, mặc định 30 phút) |
| `STATIC_TTL_SECONDS` | `21600` | Thời gian cache dữ liệu tĩnh tướng/tộc hệ/trang bị (6 giờ) |
| `PLAYER_CACHE_TTL_SECONDS` | `300` | Thời gian cache tra cứu hồ sơ & lịch sử đấu người chơi (giây) |
| `GEMINI_API_KEY` | *(trống)* | Tuỳ chọn: key Gemini API giúp trau chuốt câu nhận xét AI Coach |
| `SOURCE_TIMEOUT_SECONDS` | `15.0` | Timeout cho mỗi HTTP request tới nguồn ngoài (giây) |
| `RATE_LIMIT_SECONDS` | `1.0` | Khoảng trễ tối thiểu giữa 2 request tới cùng một host (giây) |
| `USER_AGENT` | `TFT-Live-Guide/2.0` | Header `User-Agent` định danh rõ ràng khi truy vấn dữ liệu |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | Danh sách origin được phép gọi API (phân tách bởi dấu phẩy) |
| `REFRESH_TOKEN` | *(trống)* | Nếu thiết lập, `POST /api/refresh` yêu cầu header `X-Refresh-Token` khớp giá trị này |
| `LOG_LEVEL` | `INFO` | Mức log (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `SNAPSHOT_DIR` | `data/snapshots` | Thư mục lưu snapshot JSON nguyên tử |
| `WEB_DIR` | `web` | Thư mục giao diện web tĩnh và assets |
| `PORT` | `8000` | Cổng lắng nghe khi chạy container / uvicorn |

---

## Danh sách API Endpoints

| Method | Đường dẫn | Mô tả |
| --- | --- | --- |
| `GET` | `/api/health` | Trạng thái hệ thống, số lượng thực thể, tình trạng từng nguồn, trạng thái snapshot & xác minh assets |
| `GET` | `/api/champions` | Danh sách 94 tướng Set 19 (hỗ trợ lọc `?q=...&cost=...&trait=...`, tìm được tiếng Việt không dấu) |
| `GET` | `/api/traits` | Danh sách 50 tộc hệ Set 19 kèm mốc kích hoạt và mô tả |
| `GET` | `/api/items` | Danh sách 176 trang bị Set 19 (hỗ trợ lọc `?category=...`) |
| `GET` | `/api/augments` | Danh sách 367 lõi nâng cấp Set 19 song ngữ EN/VI |
| `GET` | `/api/comps` | Danh sách đội hình meta đã gộp; mặc định sắp xếp `win_rate` giảm dần (`?sort=win_rate\|avg_placement\|pick_rate\|top4_rate`) |
| `POST` | `/api/suggest` | Nhận `{champions, items, augments, level, min_match_score}`, trả về tộc hệ kích hoạt, cảnh báo vượt cấp và gợi ý đội hình |
| `GET` | `/api/player` | Tra cứu hồ sơ theo `riot_id=Tên#Tag&region=vn`, phân tích 5 trục lối chơi, gợi ý cải thiện & đội hình phù hợp |
| `POST` | `/api/refresh` | Làm mới cache dữ liệu tĩnh & đội hình trực tiếp, ghi snapshot mới; bảo vệ bởi `X-Refresh-Token` nếu cấu hình `REFRESH_TOKEN` |
| `GET` | `/` & `/tft-live-guide.html` | Giao diện web 3 ô tương tác |
| `GET` | `/static/assets/...` | Phục vụ biểu tượng `.webp` nội bộ |

Ví dụ gọi `POST /api/suggest`:

```bash
curl -X POST http://localhost:8000/api/suggest \
  -H "Content-Type: application/json" \
  -d '{"champions": ["DA_Jax19", "DA_Sejuani19"], "items": ["DA_TitansResolve"], "augments": [], "level": 8, "min_match_score": 0}'
```

---

## Hướng dẫn cài đặt, chạy và kiểm thử

### 1. Cài đặt môi trường

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

```bash
# Linux / macOS
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Tải assets nội bộ, sinh dữ liệu offline và chạy server

```powershell
# 1. Tạo static_set19.json và tải + chuyển đổi toàn bộ icon WebP vào web/static/assets/
.\.venv\Scripts\python.exe scripts/fetch_assets.py

# 2. Kiểm tra 100% file WebP và dữ liệu snapshot
.\.venv\Scripts\python.exe scripts/verify_assets.py

# 3. Sinh gói JSON offline trong web/data/
.\.venv\Scripts\python.exe scripts/build_data.py

# 4. Khởi chạy FastAPI server
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
```

Mở trình duyệt tại [http://127.0.0.1:8000](http://127.0.0.1:8000) hoặc [http://127.0.0.1:8000/tft-live-guide.html](http://127.0.0.1:8000/tft-live-guide.html). Tài liệu OpenAPI tự động tại [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

### 3. Chạy bộ kiểm thử xác minh

```powershell
.\.venv\Scripts\python.exe scripts/verify_assets.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tests/verify_wcag.py
```

### 4. Chạy bằng Docker

```bash
docker build -t tft-live-guide .
docker run --rm -p 8000:8000 --env-file .env.example tft-live-guide
```

---

## Cơ chế chịu lỗi & Lưu ý dữ liệu

- **Tách biệt Set 19:** Không sử dụng payload CommunityDragon (`en_us.json`) do chỉ dừng ở Set 18; toàn bộ dữ liệu tĩnh Set 19 lấy từ Riot Data Dragon `16.24.1` kết hợp tra cứu `TFTSet19_latest`.
- **Giảm tải lịch sự (Graceful Degradation):** Nếu 1–3 nguồn đội hình gặp lỗi mạng hoặc cổng bảo vệ chống bot, các nguồn còn lại vẫn tự động hợp nhất và cập nhật chi tiết lỗi từng nguồn tại `/api/health`. Nếu toàn bộ 4 nguồn gián đoạn, hệ thống tự động phục vụ snapshot dự phòng (`data/snapshots/comps_set19.json` / `data/comps.json`).
- **Tuyên bố bản quyền:** Dự án không liên kết với Riot Games. Teamfight Tactics và các tài sản liên quan thuộc bản quyền Riot Games, Inc. Giấy phép mã nguồn xem tại [LICENSE](LICENSE).
