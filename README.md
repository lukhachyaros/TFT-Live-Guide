# TFT Live Guide

Gợi ý đội hình Teamfight Tactics theo tình huống thực tế trong trận: nhập tướng đang có lên bàn cờ, xem tộc hệ kích hoạt và các đội hình meta phù hợp nhất.

Mùa hiện tại: **Set 19 – Prismatic Tour** (patch 19.1).

## Tính năng

- **Ô 1 – Tướng & tộc hệ:** tìm theo tên hoặc tộc hệ, lọc theo giá vàng, kéo thả (hoặc bấm) để đưa tướng lên bàn cờ.
- **Ô 2 – Bàn cờ:** bàn 4×7, kéo để đổi chỗ, tự động xếp vị trí theo vai trò, kèm gợi ý đội hình.
- **Ô 3 – Đội hình meta:** xếp theo Top 4 từ cao xuống thấp, hiển thị tier, hạng trung bình, số tướng khớp với bàn cờ.
- **Backend FastAPI:** lấy dữ liệu tướng, tộc hệ (mốc kích hoạt thật) và ảnh từ CommunityDragon, tự chọn set mới nhất, có cache TTL, refresh nền và snapshot dự phòng khi mất mạng.

## Cấu trúc

```
app/
  main.py        API + phục vụ file tĩnh
  sources.py     nguồn dữ liệu (CommunityDragon, comps), cache TTL
data/comps.json  dữ liệu đội hình meta (patch 19.1)
web/index.html   giao diện 3 ô
Dockerfile
requirements.txt
```

## Chạy local

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Mở http://localhost:8000. Tài liệu API tự sinh tại http://localhost:8000/docs.

## Docker

```bash
docker build -t tft-live-guide .
docker run -p 8000:8000 tft-live-guide
```

## API

| Method | Đường dẫn | Mô tả |
| --- | --- | --- |
| GET | `/api/health` | Trạng thái và số tướng đã nạp |
| GET | `/api/set` | Toàn bộ tướng, tộc hệ, mốc kích hoạt, ảnh của set mới nhất |
| GET | `/api/comps?sort=top4\|avg_place` | Danh sách đội hình meta |
| POST | `/api/analyze` | Nhận `{units, sort, only_fit}`, trả về tộc hệ kích hoạt và đội hình khớp |

Ví dụ:

```bash
curl -X POST localhost:8000/api/analyze \
  -H 'content-type: application/json' \
  -d '{"units": ["Jhin", "Thresh", "Katarina"], "sort": "fit"}'
```

## Cấu hình

| Biến môi trường | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `TFT_SET` | set lớn nhất | Ép dùng một set cụ thể, ví dụ `19` |
| `SET_TTL_SECONDS` | `21600` | Thời gian cache dữ liệu tướng/tộc hệ |
| `COMPS_TTL_SECONDS` | `1800` | Thời gian cache đội hình |
| `COMPS_FILE` | `data/comps.json` | Đường dẫn file đội hình |
| `CORS_ORIGINS` | `*` | Danh sách origin, phân tách bằng dấu phẩy |
| `WEB_DIR` | `web` | Thư mục giao diện tĩnh |

## Cập nhật dữ liệu đội hình

Đội hình đọc từ `data/comps.json` theo cấu trúc:

```json
{"patch": "19.1", "updated": "2026-12-13", "source": "...",
 "comps": [{"name": "Classical Jhin", "tier": "S+", "avg_place": 4.0, "top4": 58.4, "units": ["Jhin", "Thresh"]}]}
```

Để lấy tự động từ MetaTFT, OP.GG hoặc nguồn khác, viết provider mới trả về cùng cấu trúc trong `load_comps()` (`app/sources.py`). Hãy kiểm tra điều khoản sử dụng và rate limit của từng nguồn trước khi thu thập.

## Dữ liệu và GitHub Pages

Giao diện (`web/index.html`) đọc `web/data/set.json` và `web/data/comps.json`. Hai file này được sinh bởi `scripts/build_data.py`:

- `set.json`: tướng, giá vàng, tộc hệ, mốc kích hoạt và ảnh của set mới nhất, lấy từ CommunityDragon (chỉ dùng thư viện chuẩn Python).
- `comps.json`: sao chép từ `data/comps.json`.

Workflow `.github/workflows/pages.yml` chạy script rồi deploy thư mục `web/` lên GitHub Pages mỗi lần push, mỗi 6 giờ và khi bấm chạy thủ công. Nếu CommunityDragon lỗi hoặc dữ liệu bất thường, workflow dừng và giữ nguyên bản đang chạy.

Chạy local:

```bash
python scripts/build_data.py     # tạo web/data/
uvicorn app.main:app --reload    # hoặc: python -m http.server -d web
```

Biến môi trường của script: `TFT_SET` (ép set), `CDRAGON_SOURCE` (URL hoặc đường dẫn file để chạy offline).

## Lưu ý

- Đội hình meta trong `data/comps.json` cập nhật thủ công; chưa có scraper MetaTFT/OP.GG.
- Vị trí khi "Lắp thử" do giao diện tự đề xuất theo vai trò tướng, không phải dữ liệu từ nguồn.
- Backend FastAPI (`app/`) là tuỳ chọn và độc lập với bản chạy trên GitHub Pages.
- Dự án không liên kết với Riot Games. Teamfight Tactics và các tài sản liên quan thuộc về Riot Games, Inc.

## Giấy phép

Xem file [LICENSE](LICENSE).
