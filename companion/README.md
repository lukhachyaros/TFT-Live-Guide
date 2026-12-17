# TFT Live Guide — PC Companion Live Bridge

Công cụ siêu nhẹ chạy trên Windows / macOS (dùng hoàn toàn thư viện chuẩn Python 3, **không cần `pip install`**, chỉ đọc API chính thức cục bộ của Riot Client, không đọc bộ nhớ game).

## Tính năng đồng bộ trực tiếp lên Web
- Tự động phát hiện trạng thái **Online · Sảnh chờ / Đang tìm trận / Đang trong trận / Đang Spectate** qua Riot Client LCU cục bộ (`lockfile`).
- Tự động đồng bộ **đồng hồ thời gian thực** & **danh sách 8 người chơi trong trận** từ Riot Live Client Data API (`https://127.0.0.1:2999/liveclientdata/allgamedata`).
- Kết hợp bảng điều khiển Live trên web (`/live/<ROOM_CODE>`) hoặc file `--state-file` để cập nhật **Vàng, Máu, Cấp, 3 Lõi Công Nghệ, Trang bị, Bàn cờ 4×7 và Nhật ký từng vòng đấu** — phát trực tiếp qua WebSocket cho mọi người xem và chạy **AI Chỉ Lỗi Mùa 19 theo thời gian thực**.

## Cách chạy nhanh (Windows / macOS)

1. Mở trang `/live` trên web TFT Live Guide và bấm **Mở Phòng Live Mới** để lấy `ROOM_CODE` + `HOST_TOKEN`, **hoặc** chạy lệnh tự tạo phòng:

```bash
python3 tft_live_bridge.py --server https://<BACKEND_URL> --create --riot-id "TenCuaBan#VN2"
```

2. Kết nối vào phòng đã tạo sẵn trên web:

```bash
python3 tft_live_bridge.py --server https://<BACKEND_URL> --room TFT-XXXX --token <HOST_TOKEN>
```
