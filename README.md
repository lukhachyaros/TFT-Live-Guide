# TFT Live Guide — Set 19: Prismatic Tour (Nhạc Hội Muôn Màu · Live 19.2 · PBE 19.3)

Nền tảng tra cứu meta, tối ưu đội hình, mô phỏng bàn cờ **4×7**, cố vấn Ấn/Mở khóa tướng, phân tích tài khoản **Riot ID**, soi lobby thời gian thực và **AI Coach Đấu Trường Chân Lý (Teamfight Tactics)** dành riêng cho **Mùa 19 – Prismatic Tour (Nhạc Hội Muôn Màu)**.

Ứng dụng hợp nhất dữ liệu meta trực tiếp từ 4 nguồn uy tín (**MetaTFT**, **OP.GG**, **TFTAcademy**, **TFTactics**), đồng bộ 1:1 theo phiên bản **Live `19.2`** (`19.2.0`) và **PBE `19.3`** (`19.3.0`) trên nền Riot Data Dragon **`16.24.1`**, kèm toàn bộ biểu tượng `.webp` chính chủ và bộ font `.woff2` tự lưu cục bộ.

> **Truy cập bản Live (GitHub Pages):** https://lukhachyaros.github.io/TFT-Live-Guide/
> **Backend Live API (Render Singapore):** `https://tft-live-guide-api.onrender.com` *(kết nối mặc định trên GitHub Pages cho Live Lobby Scout, phòng WebSocket `/live` & PC Companion Bridge; dữ liệu Live/PBE tự động đồng bộ qua GitHub Actions mỗi 3 giờ và sau mỗi lần cập nhật nhánh `main`.)*

---

## Thông số phiên bản & Bộ tài nguyên nội bộ

| Thành phần | Giá trị hiện tại | Ghi chú |
| --- | --- | --- |
| **Mùa giải** | **Set 19: Prismatic Tour** *(Nhạc Hội Muôn Màu)* | Tách biệt hoàn toàn với dữ liệu Set cũ |
| **Phiên bản Live / PBE** | **Live `19.2`** (`19.2.0`) · **PBE `19.3`** (`19.3.0`) | Tự động đối soát 1:1 & hiển thị Diff |
| **Riot Data Dragon** | **`16.24.1`** *(đối chiếu từ `16.23.1`)* | Ghi nhận tại `web/static/assets/manifest.json` |
| **Đội hình Meta hợp nhất** | **82 đội hình** (`web/data/comps.json`) | Hợp nhất đa nguồn, khử trùng lặp & chuẩn hóa bậc |
| **Tướng (Champions)** | **94 tướng** (`96×96` `.webp`) | Kèm chiêu thức rich scaling, chỉ số `1★–3★` & BiS 3 nhóm cho **94/94** tướng |
| **Tộc / Hệ (Traits)** | **50 tộc hệ** (`48×48` `.webp`) | Tooltip đầy đủ **50/50**, giải mã mốc & bậc hiển thị chuẩn in-game |
| **Trang bị (Items)** | **176 trang bị** (`64×64` `.webp`) | 10 Mảnh · 39 Trang bị lớn · 33 Tạo Tác Ornn · 36 Ánh Sáng · 22 Ấn · 4 Hỗ trợ · 24 Tiêu hao · 8 Đặc biệt |
| **Lõi Nâng Cấp (Augments)** | **368 lõi** (`96×96` `.webp`) | 98 Bạc · 148 Vàng · 122 Kim Cương, đầy đủ mô tả tô màu chỉ số |
| **Font tự lưu cục bộ** | **14 tệp `.woff2`** (`web/static/fonts/`) | **`Spectral`** (600/700) & **`Be Vietnam Pro`** (400–800), đầy đủ Latin + Tiếng Việt |
| **Knowledge Base & Unlocks** | **94** BiS · **32** quy tắc mở khóa · **40** nhóm Collab | Kèm **14** nguyên mẫu bài, **19** mẹo xếp bài, **14** mục tiêu mở khóa |

---

## Các tuyến trang (SPA Routes) & Tính năng nổi bật

Ứng dụng được thiết kế theo trải nghiệm chuẩn **MetaTFT × Tactics.tools × TFT Academy × Coaching TFT**, hoạt động đầy đủ cả ở chế độ **FastAPI Full-Stack** lẫn **GitHub Pages tĩnh (SPA deep routing)**:

| Tuyến trang | Chức năng chính |
| --- | --- |
| `/tier-list` | Bảng xếp hạng đội hình (`S+ / S / A / B / C`) & Bàn cờ 4×7 mở rộng trực tiếp ngay trên từng dòng |
| `/comp/<id>` | Trang chi tiết đội hình chuyên sâu & Gameplan chuẩn Coaching 3 giai đoạn |
| `/emblems` | Cố vấn Ấn Tộc/Hệ không giới hạn (`1–N` ấn), cân bằng Tank/Carry & kiểm tra hợp lệ Mở khóa |
| `/unlocks` | Kế hoạch Mở Khóa tướng đặc biệt Set 19 (Smeech, Collab → Sona, Baron Nashor, Rakan…) |
| `/builder` | Bàn cờ Lắp thử 4×7 kéo-thả, chỉnh cấp sao, gợi ý bài theo tướng/đồ/lõi đang có & mã Team Planner v2 |
| `/patch-notes` | Chi tiết chỉnh sửa bản cập nhật chính thức **Live `19.2`** theo từng tướng, tộc hệ, trang bị, lõi & hệ thống |
| `/pbe` | So sánh thay đổi **PBE `19.3`** so với Live `19.2` trực quan từng chỉ số |
| `/player` & `/player/<region>/<name>[~<tag>]` | Tra cứu hồ sơ người chơi (không cần `#Tag`), phân tích Tactics.tools, AI Coach, Lịch sử đấu Top 1–8 & Live Lobby Scout |
| `/live` & `/live/<room_code>` | Phòng Xem Trực Tiếp trận đấu qua WebSocket, AI Chỉ Lỗi Mùa 19 theo thời gian thực & PC Companion Bridge |

### 1. Tier List & Bàn đấu 4×7 mở rộng trực tiếp (`/tier-list`)
- **Bộ lọc đa chiều:** Lọc theo **Tier** (`S+ / S / A / B / C`), **Lối chơi** (Fast 8/9, Reroll 1–3 vàng, Standard…) và **Loại sát thương** (`Tất cả | AD | AP | Hỗn Hợp`).
- **Thanh phân bổ sát thương 3 đoạn (`AD% | AP% | Chuẩn%`):** Giúp đọc nhanh hồ sơ sát thương của từng bài để khắc chế Giáp / Kháng Phép.
- **Bố cục đội hình trực quan:** Phân tách rõ **Core | Flex**, huy hiệu nâng sao mục tiêu **`★★★`** (cùng cấp sao `1★/2★/3★` từng đơn vị), nhãn vai trò Carry/Tank/Unlock, nút bật/tắt **`Hiện tên`**, sao chép nhanh **`Chép mã Team Planner v2`** để dán thẳng vào client TFT, và nút **`Ghim (Pin)`** kích hoạt **HUD ghim bài xuyên trang** (sticky Pin-to-Play HUD).
- **Mở rộng bàn cờ 4×7 ngay tại dòng:** Bấm mở rộng để xem ngay bàn cờ tương tác 3 giai đoạn (**Đầu / Giữa / Cuối**), nút **`⇄ Đảo cánh`** (mirror ngang), lưới **`Tọa độ A1–D7`**, tộc hệ kích hoạt theo từng giai đoạn, thanh độ phủ hiệu ứng tiện ích (**Giảm Giáp / Giảm Kháng Phép / Giảm Hồi Máu**), và **mẹo xếp bài từ Knowledge Base** cho phép di chuột/nhấn để phát sáng đúng ô hex mục tiêu.

### 2. Chi tiết đội hình (`/comp/<id>`) & Gameplan chuẩn Coaching
- Bàn cờ **4×7** đầy đủ 3 giai đoạn (**Đầu / Giữa / Cuối**) kèm hiển thị cấp sao từng tướng, `⇄ Đảo cánh`, `Tọa độ A1–D7`, độ phủ Giảm Giáp/KP/Hồi Máu và mã Team Planner v2.
- **Bộ hướng dẫn vận hành chuẩn Coaching:**
  - **Điều kiện vào bài** (Spot / Tướng giữ máu / Mảnh đồ mở bài).
  - **Lộ trình chuyển đồ Đầu → Cuối game** (từ tướng giữ đồ sang chủ lực & chống chịu cuối trận).
  - **Ưu tiên Vòng Đi Chợ (Carousel Priority)** theo mảnh trang bị quan trọng nhất.
  - **Lộ trình Lên cấp & Roll thích ứng theo chuỗi** (`Chuỗi Thắng / Chuỗi Thua / Reroll`).
  - **Công thức Lõi Nâng Cấp** (phân bổ Kinh tế / Trang bị / Giao tranh).
  - **Mẹo Set 19 Knowledge Base** tổ chức gọn theo từng tướng trong bài và liên kết sang kế hoạch mở khóa khi đội hình có tướng Unlock.

### 3. Hồ sơ Tướng, Chiêu thức, Chỉ số & Trang bị 3 nhóm (`#champ-detail-modal`)
- Chuyển trực tiếp mốc **`1★ | 2★ | 3★`** để xem sát thương chiêu thức và chỉ số chiến đấu cập nhật tức thời.
- **Chiêu thức chuẩn Riot:** Tách rõ **Nội tại / Kích hoạt**, giữ nguyên mã màu scaling (`AD / AP / Chuẩn / HP / Khiên / Giáp / Kháng Phép / Tốc Đánh / Từ khóa`) và **thanh Mana** (`Khởi đầu / Tối đa`).
- **Lưới chỉ số 2×5 + Tầm đánh 5 ô lục giác:** Hiển thị đầy đủ HP, AD, DPS, Tốc đánh, Giáp, Kháng phép, Chí mạng, Mana và biểu đồ tầm đánh 5 hex.
- **3 kệ trang bị gợi ý cho 94/94 tướng:**
  1. **Trang Bị Lớn** *(kèm công thức 2 mảnh ghép trực quan)*.
  2. **Tạo Tác Ornn** *(Artifact tương hợp nhất)*.
  3. **Ấn Gợi Ý** *(tự động loại trừ các tộc hệ gốc của tướng)*.

### 4. Thẻ Lõi Nâng Cấp chuẩn Hextech in-game (`#augment-detail-modal`)
- Tái hiện giao diện thẻ Lõi Công Nghệ trong game với khung bát giác Hextech và huy chương theo bậc **Bạc (`Silver`) / Vàng (`Gold`) / Kim Cương (`Prismatic`)**.
- Tiêu đề dùng font serif **`Spectral`** tự lưu (phong cách Beaufort hỗ trợ đầy đủ dấu tiếng Việt) kết hợp thân chữ **`Be Vietnam Pro`** (14 tệp `.woff2` nội bộ, không phụ thuộc CDN font ngoài).
- Hỗ trợ mô tả `desc_rich` tô màu các chỉ số quan trọng cho toàn bộ **368/368** lõi nâng cấp.

### 5. Tooltip đầy đủ Tộc/Hệ (`50/50`) & Trang Bị (`176/176`) khi di chuột
- **Tooltip Tộc/Hệ (`50/50`):** Giải mã chính xác từng mốc `(2)/(4)/(6)...` từ Dynamic Assets Set 19 (hỗ trợ nội suy đường cong và các tộc hệ đa nhánh đặc biệt như Heartsteel, Pentakill, True Damage Mặt A–B, K/DA, Beach Pop). Huy hiệu lục giác CSS thuần sắp xếp chuẩn bậc **`Kim Cương > Vàng > Bạc > Đồng > Độc Nhất`**, hỗ trợ di chuột hoặc bấm khóa để làm nổi bật toàn bộ tướng thuộc tộc hệ đó.
- **Tooltip Trang Bị (`176/176`):** Hoạt động đồng nhất trên mọi trang (Tier List, Chi tiết bài, Modal Tướng, Bàn cờ, Lịch sử đấu, Live Room), hiển thị chỉ số gốc giải mã từ `statLine`, nhãn phân loại, cờ **`Duy nhất` (`Unique`)**, công thức 2 mảnh ghép và tộc hệ kích hoạt của Ấn.

### 6. Cố vấn Ấn không giới hạn (`/emblems`) & Kế hoạch Mở Khóa Tướng (`/unlocks`)
- **Cố vấn Ấn (`/emblems`):** Cho phép chọn tự do **1–N Ấn** từ 22 Ấn Set 19 (không giới hạn trần số lượng), tự động tối ưu đội hình dọc / kích mốc lớn / nâng cấp bài meta mà không ép flex dàn trải, **đảm bảo cân bằng Tank/Carry**, phân bổ chủ lực cầm Ấn chuẩn meta và **kiểm tra tính hợp lệ Mở Khóa Set 19** (chặn kết hợp các nhánh Hard-Commit xung đột).
- **Kế hoạch Mở Khóa (`/unlocks`):** Tích hợp **32 quy tắc mở khóa**, **14 mục tiêu đặc biệt** và **40 nhóm Hợp Tác (Collab)**:
  - **Smeech (7 vàng):** Lộ trình đạt Cấp 9 + ≥ 9 tộc hệ không độc nhất (hỗ trợ 0 ấn hoặc bất kỳ tổ hợp ấn nào).
  - **Collab → Sona (7 vàng):** Thiết kế thông minh 3 giai đoạn theo cấp độ — **Early Def** (giữ máu đầu trận), **Fast-10 Bridge** (cầu nối lên cấp) và **Exodia Lv.10 Flex** *(3 Collab tùy chọn)*.
  - **Baron Nashor (7 vàng)**, **Rakan (7 vàng)** và các tướng 4–5 vàng đặc thù (Mordekaiser, Teemo, Gwen, Taliyah, Akali K/DA / True Damage, Cổ Phong Xayah…) kèm cấp sao từng tướng.

### 7. Bàn cờ Lắp thử 4×7 (`/builder`)
- Kéo-thả **4×7** mượt bằng Pointer Events (chuột & cảm ứng), kéo gắn trang bị, tinh chỉnh **cấp sao `1★/2★/3★`** cho từng tướng trên sân, **`⇄ Đảo cánh`**, **`Tọa độ A1–D7`** và cảnh báo khi xếp quá giới hạn cấp độ (`Level 3–10`).
- Gợi ý bài đấu theo tình huống hiện tại (`tướng + trang bị + lõi + cấp độ`), theo dõi thanh tộc hệ kích hoạt, thanh độ phủ hiệu ứng tiện ích (Giảm Giáp/KP/Hồi Máu) và sao chép **mã Team Planner v2**.

### 8. Tra cứu Người chơi, Lịch sử đấu Top 1–8, Live Lobby Scout & AI Coach (`/player`)
- **Tìm kiếm không bắt buộc `#Tag`:** Hỗ trợ **18 máy chủ** (`VN`, `Auto`, `SG`, `KR`, `NA`, `EUW`, `EUNE`, `TW`, `JP`, `OCE`, `PH`, `TH`, `BR`, `LAN`, `LAS`, `TR`, `RU`, `ME`) kèm dropdown gợi ý tài khoản trực tiếp.
- **Phân tích chuẩn Tactics.tools & AI Coach Flex Playbook:** Chấm điểm đa trục lối chơi, nhận diện xu hướng đánh bài, thói quen ghép đồ/vận hành kết hợp Set 19 Knowledge Base *(tùy chọn gắn `GEMINI_API_KEY` để trau chuốt lời khuyên; bộ phân tích định lượng luôn chạy đầy đủ khi để trống)*.
- **Lịch sử đấu Top 1–8 kèm Lobby Drawer:** Xem đầy đủ bàn cờ 4×7, cấp sao, trang bị, Ấn/tộc hệ và **Elimination Timeline** của cả 8 người chơi trong từng trận.
- **Live Lobby Scout & Spectator Theater 8 người chơi:** Tự động kiểm tra trận đang diễn ra qua Riot API (`Account-v1` + `Spectator-TFT-v5`), hỗ trợ chế độ **Auto-Watch**, ước lượng tỉ lệ thắng và giao diện **Spectator Theater 4×7** cho cả 8 người chơi.

### 9. Phòng Xem Trực Tiếp Thời Gian Thực & PC Companion Bridge (`/live`)
- **Live Telemetry Room (`/live` & `/live/<room_code>`):** Tạo phòng công khai/riêng tư với mã `TFT-XXXX`, phát sóng thời gian thực qua **WebSocket (`/ws/live-session/{code}`)** các thông số: Vàng, Máu, Cấp độ, 3 Lõi Công Nghệ, Trang bị đang có, Bàn cờ 4×7, bảng Lobby 8 người và Nhật ký từng vòng đấu.
- **AI Chỉ Lỗi Mùa 19 theo thời gian thực (`app/live_session.py`):** Cảnh báo tức thì khi giữ mảnh đồ chưa ghép, ghép đồ bẫy (Karthus / Sona / Slayer đầu game), thiếu chống chịu hoặc thiếu Giảm Giáp/Hồi Máu, đồng thời nhắc vị trí hex tối ưu theo KB Set 19 (Alistar `A2/A6`, Locke `A3/A5`, Janna `C2/C6`).
- **PC Companion Bridge (`companion/tft_live_bridge.py`):** Tiện ích chạy trên Windows/macOS viết hoàn toàn bằng thư viện chuẩn Python 3 (**không cần `pip install`**), chỉ đọc API cục bộ chính thức của Riot Client (`lockfile` LCU & Live Client Data API `https://127.0.0.1:2999/liveclientdata/allgamedata`, không đọc bộ nhớ game) để đồng bộ trực tiếp trạng thái trận đấu lên phòng Live.
- **Kết nối Backend Live mặc định trên GitHub Pages:** Bản web tĩnh (`*.github.io`) tự động kết nối mặc định tới máy chủ **Render Singapore (`https://tft-live-guide-api.onrender.com`)** để bật sẵn Live Lobby Scout, phòng WebSocket `/live` và tải PC Companion Bridge; vẫn hỗ trợ thanh thu gọn **Đổi máy chủ / Mặc định** hoặc tham số `?api=https://<domain>` (tự kiểm tra `/healthz` và lưu `localStorage`).

### 10. Patch Notes (`/patch-notes`) & PBE Diff (`/pbe`)
- Hiển thị chi tiết thay đổi của bản **Live `19.2`** (tổng hợp Riot Patch Notes + đối chiếu DDragon `16.23.1 → 16.24.1`) và bản thử nghiệm **PBE `19.3`** so với Live `19.2` cho từng Tướng, Tộc/Hệ, Trang bị, Tạo Tác, Lõi Nâng Cấp và Hệ thống.
- Thanh điều hướng tích hợp công tắc **Live / PBE** và nút **Sync 1:1** cho phép chuyển đổi tức thì ngữ cảnh dữ liệu toàn ứng dụng.

---

## Ảnh chụp giao diện minh họa

> *Các ảnh chụp lưu trữ dưới đây minh họa bố cục Bàn cờ Hex 4×7, hộp thoại chi tiết đội hình và thiết kế Responsive Desktop / Tablet / Mobile đạt chuẩn WCAG 2.1 AA.*

### Giao diện Desktop (`1440×900`)

![Giao diện Desktop — Bàn cờ 4x7 và Gợi ý đội hình TFT Live Guide Set 19](docs/screenshots/desktop-dashboard.png)

### Chi tiết đội hình & Lộ trình lên cấp

![Chi tiết đội hình, trang bị cốt lõi và lộ trình lên cấp](docs/screenshots/comp-detail-modal.png)

### Giao diện Responsive (Tablet & Mobile)

| Tablet (`900×800` — 2 cột) | Mobile (`390×844` — Tab điều hướng) |
| :---: | :---: |
| ![Giao diện Tablet 2 cột](docs/screenshots/tablet-layout.png) | ![Giao diện Mobile dạng Tab](docs/screenshots/mobile-layout.png) |

---

## Kiến trúc hệ thống & Cấu trúc thư mục

```text
TFT-Live-Guide/
├── app/
│   ├── main.py                  # FastAPI API, WebSocket Live Room, CORS chặt chẽ, lifespan auto-sync, SPA routes
│   ├── config.py                # Settings đọc từ biến môi trường (os.getenv), không hard-code secret
│   ├── logging_config.py        # Structured JSON formatter cho Python logging
│   ├── schemas.py               # Pydantic v2 models cho toàn bộ API & domain contracts
│   ├── static_data.py           # StaticCatalog Set 19 Live/PBE (94 tướng, 50 tộc hệ, 176 trang bị, 368 lõi, scaling & tooltips)
│   ├── http_client.py           # PoliteHttpClient: User-Agent, rate limit 1.0s/host, retry/backoff, anti-bot guard
│   ├── merger.py                # Hợp nhất đội hình 4 nguồn, khử trùng lặp Jaccard, hiệu chỉnh chỉ số & phân bổ AD/AP/True
│   ├── sources.py               # CompsPipeline + TTLStore, background auto-sync 1:1, snapshot nguyên tử & fallback
│   ├── suggest.py               # Bộ chấm điểm gợi ý đội hình theo bàn cờ (match_score 0..100 + lý do tiếng Việt)
│   ├── emblem_advisor.py        # Cố vấn Ấn không giới hạn (1–N ấn), cân bằng Tank/Carry & kiểm tra hợp lệ Mở khóa
│   ├── unlock_rules.py          # 32 quy tắc Mở Khóa Set 19, 40 nhóm Collab, Smeech / Collab->Sona / Baron / Rakan planner
│   ├── knowledge_base.py        # Set 19 Knowledge Base: 94 BiS 3 nhóm, 19 mẹo xếp bài, 14 nguyên mẫu, coaching engine
│   ├── pbe.py                   # Riot Patch Notes scraper + DDragon prev->latest diff + Live-vs-PBE 1:1 diff engine
│   ├── player.py                # Tra cứu Riot ID (không cần #Tag), Top 1–8 Match Detail, Riot Live Scout & AI Coach
│   ├── live_session.py          # Quản lý phòng /live, WebSocket fan-out & AI Chỉ Lỗi Mùa 19 theo thời gian thực
│   └── adapters/                # 4 adapter chuẩn hóa nguồn Set 19 (metatft, opgg, tftacademy, tftactics)
├── companion/
│   ├── tft_live_bridge.py       # PC Companion Bridge (Python stdlib thuần): đồng bộ Riot LCU & Live Client Data API
│   └── README.md                # Hướng dẫn nhanh chạy PC Companion Bridge trên Windows/macOS
├── scripts/
│   ├── fetch_assets.py          # Tải & chuyển đổi toàn bộ icon Live+PBE chính chủ sang WebP nội bộ (96/48/64/96)
│   ├── verify_assets.py         # Kiểm tra toàn vẹn 94/50/176/368 WebP nội bộ, snapshot & gói web/data/
│   └── build_data.py            # Sinh gói JSON tĩnh cho chế độ offline & GitHub Pages (kèm các trang SPA route)
├── web/
│   ├── index.html               # Ứng dụng SPA chuẩn Dark Theme (WCAG 2.1 AA), hỗ trợ đầy đủ 9 tuyến trang & modal
│   ├── tft-live-guide.html      # Bản đồng bộ phục vụ đường dẫn /tft-live-guide.html
│   ├── 404.html                 # Deep SPA route fallback trên GitHub Pages
│   ├── riot.txt                 # Tệp xác minh tên miền Riot Developer Portal
│   ├── styles.css               # Design tokens, @font-face tự lưu, khung Hextech, responsive Desktop/Tablet/Mobile
│   ├── app.js                   # Vanilla ES2022 JS: Router SPA, bàn cờ 4×7 Pointer Events, modal, tooltip, WebSocket Live
│   ├── static/
│   │   ├── assets/              # Biểu tượng WebP nội bộ (champions, traits, items, augments) + manifest.json
│   │   └── fonts/               # 14 tệp font .woff2 tự lưu (Spectral 600/700 & Be Vietnam Pro 400–800)
│   └── data/                    # Dữ liệu JSON tĩnh sinh bởi scripts/build_data.py (comps, catalog, kb, unlocks, pbe, health)
├── data/
│   ├── comps.json               # Snapshot đội hình Set 19 dự phòng theo dõi trong repo
│   └── snapshots/               # Cache snapshot nguyên tử runtime (static_set19.json, static_set19_pbe.json, comps, pbe_changes)
├── docs/
│   ├── source_audit.md          # Báo cáo kiểm tra robots.txt, endpoint & cấu trúc 4 nguồn dữ liệu
│   └── screenshots/             # Ảnh chụp giao diện Desktop, Modal, Tablet & Mobile
├── tests/
│   ├── test_backend.py          # 59 bài test backend, merger, suggest, emblem, unlocks, tooltips, KB, player & SPA
│   ├── test_live_telemetry.py   # 3 bài test Riot Account-v1, Live Match Win Probabilities, WebSocket Live Room & /healthz CORS
│   └── verify_wcag.py           # Kiểm thử tự động tương phản WCAG 2.1 AA, ARIA, bàn phím & kiểm soát URL chính chủ
├── .github/workflows/
│   └── pages.yml                # CI/CD tự động tải missing assets, build Live comps, verify & deploy GitHub Pages (mỗi 3 giờ)
├── .env.example                 # Mẫu biến môi trường
├── Dockerfile                   # Image Python 3.12-slim chạy bằng user non-root (appuser) kèm HEALTHCHECK /healthz
├── render.yaml                  # Blueprint triển khai Render.com miễn phí (Docker, vùng Singapore, probe /healthz)
└── requirements.txt             # Phụ thuộc Python (fastapi, uvicorn[standard], httpx, Pillow)
```

---

## Công thức tổng hợp dữ liệu & chấm điểm gợi ý

### 1. Hợp nhất đội hình đa nguồn (`app/merger.py`)

- **Khử trùng lặp đội hình (Deduplication):** Hai đội hình từ các nguồn khác nhau được gộp thành một cụm khi hệ số tương đồng Jaccard trên tập `champions` chuẩn hóa đạt $\ge 0.60$, hoặc $\ge 0.50$ nếu có chung tướng chủ lực cầm trang bị cốt lõi.
- **Tổng hợp thống kê có trọng số (khi có ít nhất 1 nguồn cung cấp telemetry như MetaTFT / OP.GG):**
  Với trọng số $w_i = \max(\text{pick\_rate}_i,\; 0.1)$:
  $$\text{win\_rate} = \frac{\sum w_i \cdot \text{win\_rate}_i}{\sum w_i}, \qquad \text{avg\_placement} = \frac{\sum w_i \cdot \text{avg\_placement}_i}{\sum w_i}, \qquad \text{pick\_rate} = \overline{\text{pick\_rate}_i}$$
  Tỷ lệ vào Top 4 (`top4_rate`) cũng được tính trung bình có trọng số $w_i$ trên các nguồn có `top4_rate`.
- **Hiệu chỉnh đội hình từ Tierlist thuần túy (TFTAcademy / TFTactics):** Nếu một đội hình chưa xuất hiện trong nguồn có số liệu trận đấu, hệ thống suy ra bộ chỉ số nền theo **trung vị (median)** của các đội hình cùng bậc (`S+`, `S`, `A`, `B`, `C`) trên bản Live hiện tại và ghi rõ trong `stats_formula`.

### 2. Chấm điểm phù hợp theo bàn cờ (`app/suggest.py`)

Điểm phù hợp `match_score` (thang `0–100`) đánh giá trạng thái bàn cờ (`champions`, `items`, `augments`, `level`) theo 4 thành phần:

| Thành phần | Trọng số | Cách tính |
| --- | --- | --- |
| **Tướng cốt lõi** | **45%** | Mỗi tướng trong đội hình có trọng số `2.0` nếu nằm trong `core_items` (chủ lực/chống chịu chính), ngược lại `1.0`. |
| **Tộc / Hệ kích hoạt** | **20%** | So khớp các tộc hệ đang kích hoạt (đủ mốc) và đang kích hoạt một phần trên bàn cờ với tộc hệ kích hoạt của đội hình. |
| **Cấp độ & Tỷ lệ cửa hàng** | **15%** | So sánh cấp độ hiện tại (`Level 3..10`) với bảng tỷ lệ ra tướng chính thức của TFT và ngưỡng giá vàng chủ lực (Reroll 1–2 vàng ở Lv 5–6, Reroll 3 vàng ở Lv 7, Fast-8 4 vàng ở Lv 8, Fast-9 5 vàng ở Lv 9–10). |
| **Trang bị, Lõi & Xoay bài** | **20%** | Tối đa `10` điểm khớp trang bị hoàn chỉnh / mảnh ghép trong `core_items`; `5` điểm khớp `augments_suggested`; `5` điểm độ dễ xoay bài (thiếu tướng cốt lõi $\le 2$ vàng, trùng tộc hệ, hoặc có `early_champions` giữ máu). |

- **Phân mức khớp (`match_level`):** `high` ($\ge 55$) · `medium` ($25 \le \text{score} < 55$) · `low` ($0 < \text{score} < 25$) · `none` ($= 0$).
- **Thứ tự hiển thị:** Sắp xếp theo **`win_rate` giảm dần** (phá vỡ thế hòa theo `match_score` giảm dần, rồi `avg_placement` tăng dần).

---

## Danh sách API Endpoints (`app/main.py`)

### Dữ liệu tĩnh, Knowledge Base & Live/PBE Diff
| Method | Đường dẫn | Mô tả |
| --- | --- | --- |
| `GET` | `/api/champions` | Danh sách 94 tướng Set 19 (`?q=&cost=&trait=&env=live\|pbe`), tìm không dấu tiếng Việt, kèm chiêu thức & chỉ số `1★–3★` |
| `GET` | `/api/traits` | Danh sách 50 tộc hệ Set 19 (`?env=live\|pbe`) kèm mốc kích hoạt, bậc hiển thị & bảng hiệu ứng từng mốc |
| `GET` | `/api/items` | Danh sách 176 trang bị Set 19 (`?category=&env=live\|pbe`) kèm `stats`, công thức ghép, `is_unique` & `associated_traits` |
| `GET` | `/api/augments` | Danh sách 368 lõi nâng cấp Set 19 song ngữ EN/VI (`?tier=&env=live\|pbe`) kèm mô tả tô màu `desc_rich` |
| `GET` | `/api/knowledge` | Knowledge Base Set 19 (`?env=live\|pbe`): BiS 3 nhóm cho 94/94 tướng, 14 nguyên mẫu, 19 mẹo xếp bài & tương tác |
| `GET` | `/api/pbe/catalog` | Danh mục tĩnh đầy đủ trên máy chủ thử nghiệm PBE (`19.3`, `?refresh=false`) |
| `GET` | `/api/pbe-changes` | Patch Notes Live (`19.2`) & Live-vs-PBE (`19.3`) chi tiết từng thực thể (`?refresh=false`) |

### Đội hình Meta, Gợi ý Bàn cờ, Cố vấn Ấn & Kế hoạch Mở Khóa
| Method | Đường dẫn | Mô tả |
| --- | --- | --- |
| `GET` | `/api/comps` | Danh sách đội hình meta hợp nhất (`?sort=win_rate\|avg_placement\|pick_rate\|top4_rate`) |
| `POST` | `/api/suggest` | Gợi ý đội hình theo `{champions, items, augments, level, min_match_score}` kèm tộc hệ kích hoạt & cảnh báo vượt cấp |
| `GET` | `/api/emblems` | Danh sách 22 Ấn Tộc/Hệ Set 19 (`?env=live\|pbe`) |
| `POST` | `/api/emblem-advisor` | Cố vấn đội hình tối ưu cho `1–N` Ấn bất kỳ, cân bằng Tank/Carry & kiểm tra hợp lệ Mở khóa |
| `GET` | `/api/unlocks` | Danh mục 32 quy tắc Mở khóa, 14 mục tiêu, 40 nhóm Collab & blueprint (`?env=live\|pbe`) |
| `POST` | `/api/unlock-planner` | Lập kế hoạch mở khóa (Smeech, Collab → Sona 3 giai đoạn, Baron Nashor, Rakan…) kèm cấp sao từng tướng |

### Tra cứu Người chơi, Lịch sử đấu Top 1–8 & Live Lobby Scout
| Method | Đường dẫn | Mô tả |
| --- | --- | --- |
| `GET` | `/api/player/search` | Gợi ý tài khoản theo tên người chơi không cần `#Tag` (`?q=&region=vn&limit=8`) |
| `GET` | `/api/player` | Phân tích hồ sơ (`?riot_id=&region=vn&refresh=false`), thống kê Tactics.tools, AI Coach Flex Playbook & lịch sử đấu |
| `GET` | `/api/player/live` | Live Lobby Scout qua Riot Spectator-TFT-v5 (`?riot_id=&region=vn&puuid=&refresh=false`), ước lượng tỉ lệ thắng & 8 người chơi |
| `GET` | `/api/match/{match_id}` | Chi tiết Top 1–8 đầy đủ của một trận (`?region=vn&focus_riot_id=&shard=`) kèm bàn cờ 4×7 & Elimination Timeline |

### Phòng Xem Trực Tiếp (`/live`) & WebSocket Telemetry
| Method | Đường dẫn | Mô tả |
| --- | --- | --- |
| `POST` | `/api/live-session/create` | Khởi tạo phòng Xem Trực Tiếp mới, trả về `room_code` (`TFT-XXXX`) và `host_token` |
| `GET` | `/api/live-session/active/list` | Danh sách phòng Live công khai đang hoạt động (`?limit=15`) |
| `GET` | `/api/live-session/by-player` | Tìm phòng Live đang mở theo `?riot_id=` |
| `GET` | `/api/live-session/companion-script` | Tải trực tiếp tệp `companion/tft_live_bridge.py` để chạy PC Companion Bridge |
| `GET` | `/api/live-session/{code}` | Lấy trạng thái hiện tại của phòng Live (vàng, máu, cấp, bàn cờ 4×7, 3 lõi, nhật ký & cảnh báo AI) |
| `POST` | `/api/live-session/{code}/push` | Đẩy telemetry mới vào phòng Live (yêu cầu header `X-Host-Token`) |
| `DELETE` | `/api/live-session/{code}` | Đóng phòng Live (yêu cầu header `X-Host-Token`) |
| `WS` | `/ws/live-session/{code}` | Kênh WebSocket phát sóng thời gian thực cho toàn bộ người xem trong phòng |

### Hệ thống & Giao diện Web
| Method | Đường dẫn | Mô tả |
| --- | --- | --- |
| `GET` | `/healthz` | Probe kiểm tra sức khỏe siêu nhẹ cho Render.com & Docker `HEALTHCHECK` (`{"ok": true, "service": "tft-live-guide"}`) |
| `GET` | `/api/health` | Trạng thái hệ thống, phiên bản Live/PBE/DDragon, số lượng thực thể, tình trạng 4 nguồn & xác minh assets |
| `POST` | `/api/refresh` | Làm mới 1:1 toàn bộ dữ liệu Live, PBE & đội hình meta (yêu cầu `X-Refresh-Token` nếu cấu hình `REFRESH_TOKEN`) |
| `GET` | `/`, `/tier-list`, `/comp/{comp_id}`, `/emblems`, `/unlocks`, `/builder`, `/patch-notes`, `/pbe`, `/player/{rest}`, `/live/{room_code}`, `/tft-live-guide.html` | Phục vụ giao diện SPA tương tác |
| `GET` | `/static/assets/...`, `/static/fonts/...`, `/riot.txt` | Phục vụ biểu tượng `.webp`, font `.woff2` nội bộ & tệp xác minh Riot |

Ví dụ gọi `POST /api/suggest`:

```bash
curl -X POST http://localhost:8000/api/suggest \
  -H "Content-Type: application/json" \
  -d '{"champions": ["DA_Jax19", "DA_Sejuani19"], "items": ["DA_TitansResolve"], "augments": [], "level": 8, "min_match_score": 0}'
```

---

## Biến môi trường (`app/config.py` & `.env.example`)

| Biến môi trường | Mặc định | Mô tả |
| --- | --- | --- |
| `TFT_SET` | `19` | Mùa TFT mục tiêu (Set 19 – Prismatic Tour) |
| `TFT_PATCH` | *(trống — tự động nhận diện)* | Để trống để tự đồng bộ phiên bản Live 1:1 từ Riot DDragon & MetaTFT (hiện `19.2`) |
| `CACHE_TTL_SECONDS` | `1800` | Thời gian cache danh sách đội hình (giây, mặc định 30 phút) |
| `STATIC_TTL_SECONDS` | `21600` | Thời gian cache dữ liệu tĩnh Live (6 giờ) |
| `PBE_TTL_SECONDS` | `3600` | Thời gian cache dữ liệu & bảng diff PBE (1 giờ) |
| `AUTO_SYNC_INTERVAL_SEC` | `900` | Chu kỳ tự động đồng bộ nền Live/PBE (giây, mặc định 15 phút; đặt `0` để tắt) |
| `PLAYER_CACHE_TTL_SECONDS` | `300` | Thời gian cache hồ sơ & lịch sử đấu người chơi (5 phút) |
| `LIVE_MATCH_CACHE_TTL_SECONDS` | `25` | Thời gian cache Riot Live Lobby Scout (25 giây) |
| `RIOT_API_KEY` | *(trống)* | Tùy chọn: API key Riot Games để kích hoạt Live Lobby Scout (`Account-v1` & `Spectator-TFT-v5`) |
| `GEMINI_API_KEY` | *(trống)* | Tùy chọn: API key Gemini giúp trau chuốt câu nhận xét AI Coach (engine định lượng vẫn chạy đầy đủ khi trống) |
| `SOURCE_TIMEOUT_SECONDS` | `15.0` | Timeout cho mỗi HTTP request tới nguồn ngoài (giây) |
| `RATE_LIMIT_SECONDS` | `1.0` | Khoảng trễ tối thiểu giữa 2 request tới cùng một host (giây) |
| `USER_AGENT` | `TFT-Live-Guide/2.0` | Header `User-Agent` định danh khi truy vấn dữ liệu |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000,https://lukhachyaros.github.io` | Danh sách origin được phép gọi API (kèm regex cho `*.github.io`, `*.onrender.com`, `*.run.app`, `*.cloud.run`) |
| `REFRESH_TOKEN` | *(trống)* | Nếu thiết lập, `POST /api/refresh` yêu cầu header `X-Refresh-Token` khớp giá trị này |
| `LOG_LEVEL` | `INFO` | Mức log (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `SNAPSHOT_DIR` | `data/snapshots` | Thư mục lưu snapshot JSON nguyên tử |
| `WEB_DIR` | `web` | Thư mục giao diện web tĩnh, assets & fonts |
| `DATA_DIR` / `COMPS_FILE` | `data` / `data/comps.json` | Thư mục dữ liệu & tệp snapshot đội hình dự phòng |
| `PORT` | `8000` | Cổng lắng nghe khi chạy container / uvicorn |

---

## Hướng dẫn cài đặt, build dữ liệu, chạy cục bộ & kiểm thử

### 1. Cài đặt môi trường

```bash
# Linux / macOS
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Đồng bộ assets, build gói dữ liệu tĩnh & chạy FastAPI server

```bash
# 1. Tải & chuyển đổi toàn bộ icon Live + PBE còn thiếu sang WebP nội bộ trong web/static/assets/
python3 scripts/fetch_assets.py --only-missing

# 2. Sinh toàn bộ gói JSON tĩnh trong web/data/ (thêm BUILD_LIVE_COMPS=1 để làm mới trực tiếp từ 4 nguồn + PBE)
BUILD_LIVE_COMPS=1 python3 scripts/build_data.py

# 3. Xác minh 100% file WebP (94/50/176/368), snapshot & web/data/
python3 scripts/verify_assets.py

# 4. Khởi chạy FastAPI server (hỗ trợ cả REST API, WebSocket /ws/live-session & giao diện SPA)
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Mở trình duyệt tại `http://127.0.0.1:8000` (tài liệu OpenAPI tự động tại `http://127.0.0.1:8000/docs`).

### 3. Chạy PC Companion Bridge (đồng bộ trực tiếp từ Riot Client vào `/live`)

```bash
# Tự tạo phòng Live mới và tự động đồng bộ từ Riot Client cục bộ (không cần pip install)
python3 companion/tft_live_bridge.py --server http://127.0.0.1:8000 --create --riot-id "TenCuaBan#VN2"

# Hoặc kết nối vào phòng đã tạo sẵn trên trang /live
python3 companion/tft_live_bridge.py --server http://127.0.0.1:8000 --room TFT-XXXX --token <HOST_TOKEN>
```

### 4. Chạy bộ kiểm thử & kiểm tra chất lượng

```bash
# Kiểm thử backend chính (59 test cases)
python3 -m pytest tests/test_backend.py -q

# Chạy toàn bộ test suite (62 test cases gồm cả tests/test_live_telemetry.py)
python3 -m pytest tests/ -q

# Kiểm thử tương phản WCAG 2.1 AA, ARIA, bàn phím & kiểm soát asset/URL chính chủ
python3 tests/verify_wcag.py

# Xác minh toàn vẹn 94 tướng / 50 tộc hệ / 176 trang bị / 368 lõi WebP & snapshot
python3 scripts/verify_assets.py
```

### 5. Chạy bằng Docker & Triển khai miễn phí trên Render.com (`render.yaml`)

```bash
docker build -t tft-live-guide .
docker run --rm -p 8000:8000 --env-file .env.example tft-live-guide
```

- **Render.com Blueprint miễn phí ([render.yaml](render.yaml)):** Triển khai dịch vụ Web (`tft-live-guide-api`, Docker runtime, vùng `singapore`, health probe `/healthz`, tự động deploy theo nhánh `main`). Bản GitHub Pages kết nối mặc định tới `https://tft-live-guide-api.onrender.com`, đồng thời hỗ trợ đổi sang server tự host qua mục **Đổi máy chủ** trên `/live` hoặc tham số `?api=https://<service>.onrender.com`.

---

## Lịch sử phát triển & Các mốc Commit chính trên GitHub

Tiến trình phát triển toàn dự án từ commit khởi tạo (`daa0d91`) đến bản mới nhất trên `origin/main` (`749bd2d`, tổng cộng **34 commits** từ hai cộng tác viên **`Yaros` (`lukhachyaros`)** và **`chu0n6-iot` (`CHU0N6-IOT`)**):

### Giai đoạn 1 — Khởi tạo nền tảng, Bàn cờ 4×7 & Dữ liệu Set 19 đa nguồn (`Yaros` / `lukhachyaros`)
- `daa0d91` · Khởi tạo kho mã nguồn với giấy phép MIT (`LICENSE`).
- `6047082` · Xây dựng backend FastAPI, giao diện web demo, dữ liệu đội hình ban đầu và `README.md`.
- `c7b66f4` · Thiết kế lại giao diện với bàn cờ Hex 4×7, khung tìm kiếm thu gọn và chế độ lắp thử (ghost lineup).
- `a15f387` · Thiết lập GitHub Actions workflow (`.github/workflows/pages.yml`) tự động triển khai GitHub Pages.
- `0145d61` · Tích hợp tải dữ liệu mùa giải thực tế.
- `efb5432` · Nâng cấp toàn diện sang **TFT Set 19** hợp nhất đa nguồn (MetaTFT, OP.GG, TFTAcademy, TFTactics) kèm pipeline tải biểu tượng `.webp` nội bộ, bộ kiểm thử WCAG AA và ảnh chụp giao diện.
- `7b07073`, `47aeecf` · Hỗ trợ đường dẫn con trên GitHub Pages, chế độ gợi ý đội hình tĩnh (static suggest) và chuẩn hóa liên kết truy cập trực tiếp.
- `62ef963` · Ra mắt tính năng tra cứu hồ sơ **Riot#ID**, lịch sử đấu và bộ **AI/Statistical TFT Coach** (`app/player.py`).

### Giai đoạn 2 — Đồng bộ 1:1 Live/PBE, Đa tuyến SPA, Cố vấn Ấn & Set 19 Knowledge Base (`chu0n6-iot`)
- `b9702f9` · Bổ sung đầy đủ biểu tượng chính chủ cho lõi/tướng/trang bị, cơ chế **Real-time 1:1 Live Sync**, và trang đối chiếu **Patch 19.2 & PBE 19.3 Diff** (`app/pbe.py`).
- `9670828` · Tái cấu trúc thành ứng dụng **SPA đa tuyến** (`/tier-list`, `/comp/<id>`, `/builder`, `/patch-notes`, `/pbe`, `/player`), hiển thị Tier List chuẩn TFT Academy và lược bỏ nguồn nhiễu.
- `db962bb`, `9f6f262`, `c15fbcf` · Xây dựng **Cố vấn Ấn Tộc/Hệ (`/emblems`, `app/emblem_advisor.py`)**, gỡ bỏ giới hạn 1–5 ấn để hỗ trợ chọn không giới hạn `1–N` ấn và chuẩn hóa cân bằng Tank/Carry đồng bộ giữa backend và static engine.
- `1982e7a`, `44a8fc1`, `50d923f`, `281ed80` · Nâng cấp trang `/player`: tìm kiếm **không bắt buộc `#Tag`**, phân tích đa trục chuẩn **Tactics.tools**, **AI Coach Flex Playbook** minh họa, chi tiết **Top 1–8 Match Lobby** (kèm sửa SPA deep routing `404.html` và preflight-free fetch trên GitHub Pages).
- `726aed2`, `a9766f3` · Tích hợp **Set 19 Knowledge Base** (`app/knowledge_base.py`), xuất **mã Team Planner v2**, chuyển cảnh 60fps và sắp xếp mẹo Set 19 gọn gàng theo từng tướng trong hướng dẫn bài.

### Giai đoạn 3 — Coaching UX, Hồ sơ Tướng 3 kệ trang bị, Thẻ Lõi Hextech & Tooltip Toàn diện (`CHU0N6-IOT` / `chu0n6-iot`)
- `ca4db4e` · Đột phá UX chuẩn MetaTFT × Tactics.tools × Coaching: phân tách **Core | Flex**, `★★★`, bộ lọc `AD/AP/Hỗn Hợp`, ẩn/hiện tên, **Champion Inspector Modal (`1★/2★/3★`)**, parse token scaling chiêu thức, huy hiệu bậc tộc hệ lục giác CSS thuần, bàn cờ 3 giai đoạn + `Đảo cánh` + `A1–D7` + thanh độ phủ Giảm Giáp/KP/Hồi Máu, và HUD ghim bài xuyên trang.
- `72faefb` · Mở rộng **bàn cờ 4×7 trực tiếp ngay trong Tier List**, bổ sung **3 kệ trang bị gợi ý cho 94/94 tướng** (Trang bị lớn · Tạo Tác Ornn · Ấn gợi ý), thiết kế **Thẻ Lõi Công Nghệ chuẩn Hextech in-game** và nhúng cục bộ **14 tệp font `.woff2`** (`Spectral` + `Be Vietnam Pro`).
- `96bc590`, `f608d84`, `82310e3` *(cùng 2 merge `b5ddb36`, `ff06ec1`)* · Bổ sung **hệ thống Mở Khóa Set 19 (`/unlocks`, `app/unlock_rules.py`)** kiểm tra tính hợp lệ trong Cố vấn Ấn, xây dựng **Smeech / Collab → Sona Unlock Planner** 3 giai đoạn theo cấp độ (*Early Def · Fast-10 Bridge · Exodia Lv.10 Flex*), và hiển thị cấp sao từng tướng xuyên suốt Unlock / Comp / Builder 4×7.
- `0bccf54` · Hoàn thiện **Tooltip đầy đủ theo từng mốc cho 50/50 Tộc/Hệ** (nội suy đường cong & tộc hệ đa nhánh Set 19) và **Tooltip chỉ số gốc toàn trang cho 176/176 Trang bị**.

### Giai đoạn 4 — Live Lobby Scout, Spectator Theater 8 Người, Phòng Trực Tiếp & Render Blueprint (`chu0n6-iot`)
- `2f8b873`, `8cd539b` · Ra mắt **Riot Live Lobby Scout**, chế độ **Auto-Watch**, **Spectator Theater 4×7 cho cả 8 người chơi**, **Elimination Timeline**, xử lý con trỏ trang bị OP.GG RSC và làm giàu dữ liệu PUUID/Ấn.
- `566dde9` · Thêm tệp xác minh Riot Developer Portal (`web/riot.txt`).
- `4254b46` · Ra mắt hệ thống theo dõi trận đấu thời gian thực: **Phòng Live Telemetry (`/live` & `/live/<room_code>`)** phát sóng **WebSocket**, **AI Chỉ Lỗi Mùa 19 từng vòng** (`app/live_session.py`), **PC Companion Bridge** (`companion/tft_live_bridge.py`) đọc Riot LCU/Live Client Data cục bộ và bộ kiểm thử `tests/test_live_telemetry.py`.
- `791bc0e`, `749bd2d` · Bổ sung **Render.com Blueprint miễn phí (`render.yaml`)**, endpoint health probe `/healthz` (Render & `Dockerfile` `HEALTHCHECK`), mở rộng CORS `*.onrender.com`, giao diện **Kết nối Backend Live** *(thu gọn khi đã kết nối, hỗ trợ `?api=`)* và kết nối mặc định GitHub Pages tới máy chủ **Render Singapore (`tft-live-guide-api.onrender.com`)**.

---

## Cơ chế chịu lỗi, Lưu ý dữ liệu & Bản quyền

- **Chuẩn hóa riêng Set 19:** Không sử dụng payload CommunityDragon (`en_us.json`) đã cũ; toàn bộ dữ liệu tĩnh Live & PBE Set 19 được tổng hợp từ Riot Data Dragon (`16.24.1`) kết hợp nguồn tra cứu chính thức `TFTSet19_latest` và `TFTSet19_pbe`.
- **Giảm tải lịch sự (Graceful Degradation):** Nếu 1–3 nguồn đội hình gặp lỗi mạng hoặc cổng bảo vệ chống bot, các nguồn còn lại vẫn tự động hợp nhất và ghi nhận chi tiết tại `/api/health`. Khi tất cả nguồn ngoài gián đoạn, hệ thống tự động phục vụ từ snapshot nguyên tử (`data/snapshots/comps_set19.json` / `data/comps.json`).
- **Tuyên bố bản quyền:** Dự án không liên kết, tài trợ hay được xác nhận bởi Riot Games. *Teamfight Tactics* và toàn bộ hình ảnh/tài sản liên quan thuộc bản quyền Riot Games, Inc. Mã nguồn phát hành theo giấy phép MIT — xem chi tiết tại [LICENSE](LICENSE) và báo cáo kiểm tra nguồn dữ liệu tại [docs/source_audit.md](docs/source_audit.md).
