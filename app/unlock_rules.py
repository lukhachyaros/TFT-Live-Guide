"""Official TFT Set 19 (Patch 19.2) Champion Unlock Rules, Compatibility Guard & Special Unlock Comp Solver.

Enforces real in-game Set 19 unlock feasibility across the Emblem Advisor so
mutually exclusive early-game unlock paths (e.g. Pentakill Mordekaiser vs
Hyperpop Teemo, K/DA Akali vs True Damage Akali, Gu Feng units without Xayah)
can NEVER be blindly combined.

Also powers the interactive Unlock & Collab Comp Planner:
  - Smeech (7-cost): Level 9 + >= 9 active non-unique traits (supports 0 or any emblems)
  - Collab -> Sona (7-cost): All 40 official Set 19 Collab groups + custom Collab picker -> Lv.10 Sona
  - Baron Nashor (7-cost): Malzahar 60,000 damage + 5 ensemble instruments
  - Rakan (7-cost): 4-win or 3-loss streak at Level 8+
  - All major 5-cost / 4-cost / archetype unlocks (Mordekaiser, Teemo, Gwen, Taliyah,
    Akali K/DA, Akali True Damage, Gu Feng Xayah trio, Thresh, Aphelios, Seraphine, Pyke, Vladimir, Alistar)
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from .schemas import Champion, CompTraitSummary, Trait
from .suggest import CatalogProtocol

# Hard early/mid-game commitment groups that CANNOT realistically coexist on the same board.
HARD_COMMIT_GROUPS: set[str] = {
    "pentakill",
    "hyperpop",
    "kda_akali",
    "td_akali",
    "ionic_gwen",
    "classical_thresh",
    "beachpop_taliyah",
    "baron_malz",
    "sona_collab",
    "seraphine_reroll",
}

COMMIT_GROUP_LABELS_VI: dict[str, str] = {
    "pentakill": "Pentakill (Mordekaiser)",
    "hyperpop": "Hyperpop (Teemo / Kobuko / Lulu / Tristana)",
    "kda_akali": "K/DA (Akali K/DA)",
    "td_akali": "True Damage (Akali True Damage)",
    "ionic_gwen": "Ionic Spark (Gwen)",
    "classical_thresh": "Cổ Điển (Thresh)",
    "beachpop_taliyah": "Beach Pop (Taliyah)",
    "baron_malz": "Malzahar → Baron Nashor",
    "sona_collab": "Collab → Sona",
    "seraphine_reroll": "Reroll Stage 2 (Seraphine)",
    "gufeng_xayah": "Cổ Phong (cần Xayah)",
    "smeech_9traits": "Smeech (9 tộc/hệ ở Cấp 9)",
    "rakan_streak": "Rakan (chuỗi ở Cấp 8+)",
}

# Exact Patch 19.2 official unlock specifications for all 32 unlockable Set 19 champions.
SET19_UNLOCK_RULES: dict[str, dict[str, Any]] = {
    # --- 7-cost Special Quest Unlocks ---
    "DA_Smeech19": {
        "champion_id": "DA_Smeech19",
        "cost": 7,
        "commit_group": "smeech_9traits",
        "is_hard_commit": False,
        "level_required": 9,
        "requires_non_unique_traits": 9,
        "condition_vi": "Đạt Cấp 9 và kích hoạt từ 9 tộc/hệ không phải duy nhất trở lên cùng lúc.",
        "condition_en": "Reach Level 9 and activate 9 or more non-unique traits.",
        "tip_vi": "Tận dụng R&B (Mel/Rell kích ở 1) + Heartsteel (K'Sante/Yone kích ở 1) + Jazz (Lucian/Galio/Bard) để chạm mốc 9 tộc/hệ rồi thay tướng kẹp bằng Smeech.",
    },
    "DA_Sona19": {
        "champion_id": "DA_Sona19",
        "cost": 7,
        "commit_group": "sona_collab",
        "is_hard_commit": True,
        "level_required": 10,
        "requires_collab": True,
        "condition_vi": "Đạt Cấp 10 và tướng Collab được truyền cảm hứng 20 lần trong giao tranh người chơi.",
        "condition_en": "Reach Level 10 and have Collab champions inspired 20 times during player combat.",
        "tip_vi": "Mỗi trận có 1 nhóm 5–6 tướng Collab cố định. Kích sớm 3–5 Collab với dàn Tank trâu chịu đòn 8 lần để farm đủ 20 cảm hứng rồi lên 10 mở Sona.",
    },
    "DA_BaronNashor19": {
        "champion_id": "DA_BaronNashor19",
        "cost": 7,
        "commit_group": "baron_malz",
        "is_hard_commit": True,
        "level_required": 0,
        "requires_any_units": ["DA_Malzahar19"],
        "condition_vi": "Thu thập đủ 5 nhạc cụ/thành viên nhóm nhạc Baron từ cửa hàng và gây 60.000 sát thương bằng Malzahar mạnh nhất.",
        "condition_en": "Collect all 5 members of Baron's ensemble and deal 60,000 damage with your strongest Malzahar.",
        "tip_vi": "Chơi Malzahar cầm đồ AP sớm (Găng Bảo Thạch + Mũ Phù Thủy + Chùy Đoản Côn) kèm 5 Phi Thường / Tank Ekko để đạt 60k sát thương; Baron chiếm 2 slot và cướp chí mạng.",
    },
    "DA_Rakan19": {
        "champion_id": "DA_Rakan19",
        "cost": 7,
        "commit_group": "rakan_streak",
        "is_hard_commit": False,
        "level_required": 8,
        "special_quest": True,
        "condition_vi": "Thắng 4 giao tranh liên tiếp ở Cấp 8+ HOẶC Thua 3 giao tranh liên tiếp ở Cấp 8+.",
        "condition_en": "Win 4 combats in a row at Level 8+ OR lose 3 combats in a row at Level 8+.",
        "tip_vi": "Phân thân Boy Band của Rakan tính là quân cờ độc lập và sao chép trang bị hoàn chỉnh/Ánh Sáng/Ấn (ưu tiên Lời Thề Hộ Vệ + Mũ Thích Nghi + Quỷ Thư/Trượng Hư Vô).",
    },
    # --- 5-cost Hard Early-Game Commit Unlocks ---
    "DA_Mordekaiser19": {
        "champion_id": "DA_Mordekaiser19",
        "cost": 5,
        "commit_group": "pentakill",
        "is_hard_commit": True,
        "level_required": 0,
        "requires_traits_any": [("DA_Pentakill19", 3)],
        "condition_vi": "Đạt tổng 9 cấp sao tướng Pentakill khác nhau trên sân.",
        "condition_en": "9 unique star levels of Pentakill.",
        "tip_vi": "Phải đánh khung Pentakill từ đầu–giữa trận (Gnar, Olaf, Karthus, Viego, Yorick, Kayle 2★) — KHÔNG thể ghép chung với Hyperpop (Teemo) hay Ionic Spark (Gwen).",
    },
    "DA_Teemo19": {
        "champion_id": "DA_Teemo19",
        "cost": 5,
        "commit_group": "hyperpop",
        "is_hard_commit": True,
        "level_required": 0,
        "requires_traits_any": [("DA_GlitterBomb19", 2)],
        "condition_vi": "Thu thập đủ 900 điểm Phấn Khích Hyperpop.",
        "condition_en": "Collect 900 Hyperpop Hype.",
        "tip_vi": "Bắt buộc chơi Hyperpop từ đầu Stage 2–3 và lên sao sớm (Ziggs, Kobuko, Lulu, Tristana) để tích đủ 900 Phấn Khích — KHÔNG thể kẹp vào bài Pentakill/Mordekaiser.",
    },
    "DA_AkaliKDA19": {
        "champion_id": "DA_AkaliKDA19",
        "cost": 5,
        "commit_group": "kda_akali",
        "is_hard_commit": True,
        "level_required": 0,
        "exclusive_with": ["DA_Akali_TrueDamage19"],
        "requires_traits_any": [("DA_KDA19", 3)],
        "condition_vi": "Đạt 12 cấp sao tướng K/DA khác nhau khi CHƯA mở khóa Akali True Damage.",
        "condition_en": "12 unique star levels of K/DA without True Damage Akali unlocked.",
        "tip_vi": "Loại trừ tuyệt đối với Akali True Damage. Phải chơi dọc K/DA (Lillia, Neeko, Gragas, Evelynn, Kai'Sa, Ahri, Leona) lên 2–3 sao.",
    },
    "DA_Akali_TrueDamage19": {
        "champion_id": "DA_Akali_TrueDamage19",
        "cost": 5,
        "commit_group": "td_akali",
        "is_hard_commit": True,
        "level_required": 0,
        "exclusive_with": ["DA_AkaliKDA19"],
        "requires_traits_any": [("DA_TrueDamage19", 3)],
        "condition_vi": "Kiếm đủ 320 điểm Hào Nhoáng True Damage khi CHƯA mở khóa Akali K/DA.",
        "condition_en": "Earn 320 True Damage Bling without K/DA Akali unlocked.",
        "tip_vi": "Loại trừ tuyệt đối với Akali K/DA. Chơi khung True Damage từ giữa trận (Kennen, Qiyana, Ekko, Senna, Yasuo) để tích đủ 320 Hào Nhoáng.",
    },
    "DA_Gwen19": {
        "champion_id": "DA_Gwen19",
        "cost": 5,
        "commit_group": "ionic_gwen",
        "is_hard_commit": True,
        "level_required": 0,
        "requires_traits_any": [("DA_IonicSpark19", 3)],
        "condition_vi": "Người hâm mộ Ionic Spark cổ vũ đủ 250 lần.",
        "condition_en": "Ionic Spark fans cheer 250 times.",
        "tip_vi": "Cần kích Ionic Spark từ sớm (Elise, Yunara, Annie, Lux, Briar, Jinx, Aurora, Shyvana) để tích đủ 250 lần cổ vũ.",
    },
    "DA_Taliyah19": {
        "champion_id": "DA_Taliyah19",
        "cost": 5,
        "commit_group": "beachpop_taliyah",
        "is_hard_commit": True,
        "level_required": 0,
        "requires_traits_any": [("DA_OceanSong19", 3)],
        "condition_vi": "1 tướng thuộc mỗi bậc giá (1, 2, 3, 4, 5 vàng) bắt đầu giao tranh trên ô Beach Pop.",
        "condition_en": "A champion of each cost (1-5) starts combat in a Beach Pop hex.",
        "tip_vi": "Cần kích Beach Pop để mở ô Beach Pop. Nếu thiếu tướng 5 vàng, hãy mở khóa nhanh Pyke (85 vàng) hoặc Vladimir (1 tướng 2 hàng đầu) để đặt vào ô Beach Pop.",
    },
    "DA_Janna19": {
        "champion_id": "DA_Janna19",
        "cost": 5,
        "commit_group": "gufeng_xayah",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_any_units": ["DA_Xayah19"],
        "condition_vi": "Kiếm đủ 25 vàng lợi tức trong khi triển khai Xayah trên sân.",
        "condition_en": "Earn 25 interest while fielding Xayah.",
        "tip_vi": "Bắt buộc có Xayah trên sân để mở khóa (kết hợp giữ kinh tế 50+ vàng). Đặt Janna ô C2/C6 để hất tung góc carry địch.",
    },
    "DA_LeeSin19": {
        "champion_id": "DA_LeeSin19",
        "cost": 5,
        "commit_group": "gufeng_xayah",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_any_units": ["DA_Xayah19"],
        "condition_vi": "Gây đủ 40 sát thương lên Linh Thú đối thủ khi đang triển khai Xayah.",
        "condition_en": "Deal 40 player damage while fielding Xayah.",
        "tip_vi": "Bắt buộc có Xayah trên sân và đánh thắng chuỗi giao tranh giữa–cuối trận.",
    },
    "DA_Aphelios19": {
        "champion_id": "DA_Aphelios19",
        "cost": 5,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_any_units": ["DA_Alune19", "DA_Yone19"],
        "condition_vi": "Sở hữu Alune 2 sao hoặc Yone 2 sao.",
        "condition_en": "Field a 2-star Alune or 2-star Yone.",
        "tip_vi": "Chỉ mở được khi lên 2★ Alune hoặc Yone (thường trong bài Heartsteel hoặc 5 Phi Thường).",
    },
    # --- 5-cost Universal Flex Unlocks ---
    "DA_Pyke19": {
        "champion_id": "DA_Pyke19",
        "cost": 5,
        "commit_group": "flex_universal",
        "is_hard_commit": False,
        "level_required": 0,
        "condition_vi": "Có từ 85 Vàng trở lên khi kết thúc giao tranh.",
        "condition_en": "Have 85 or more gold at the end of combat.",
        "tip_vi": "Tướng 5 vàng mở khóa linh hoạt không phụ thuộc tộc hệ — tích kinh tế >85 vàng 1 vòng là mở được ngay.",
    },
    "DA_Vladimir19": {
        "champion_id": "DA_Vladimir19",
        "cost": 5,
        "commit_group": "flex_universal",
        "is_hard_commit": False,
        "level_required": 0,
        "condition_vi": "Chỉ đặt duy nhất 1 tướng ở 2 hàng trên của bàn đấu.",
        "condition_en": "Only 1 champion in the 2 front rows of the battlefield.",
        "tip_vi": "Mở khóa siêu dễ trên mọi đội hình (chỉ cần xếp solo 1 tank ở 2 hàng đầu trong 1 vòng đấu).",
    },
    # --- 4-cost Unlocks ---
    "DA_Alistar19": {
        "champion_id": "DA_Alistar19",
        "cost": 4,
        "commit_group": "flex_universal",
        "is_hard_commit": False,
        "level_required": 0,
        "condition_vi": "Trang bị 1 Giáp Lưới (hoặc đồ ghép từ Giáp Lưới) cho Thuật Sư hoặc Xạ Thủ (trừ Gnar & Jhin).",
        "condition_en": "Equip a Chain Vest item to a Caster or Marksman (except Gnar & Jhin).",
        "tip_vi": "Mở khóa flex dễ nhất mùa — kể cả Ấn ghép từ Giáp Lưới lắp lên Thuật Sư/Xạ Thủ cũng kích hoạt được.",
    },
    "DA_Thresh19": {
        "champion_id": "DA_Thresh19",
        "cost": 4,
        "commit_group": "classical_thresh",
        "is_hard_commit": True,
        "level_required": 0,
        "requires_traits_any": [("DA_Virtuosos19", 2)],
        "condition_vi": "Kẻ địch bị Mê Hoặc tổng cộng 275 giây bởi tướng Cổ Điển.",
        "condition_en": "Enemies spend 275 seconds Captivated by Classical.",
        "tip_vi": "Cần chơi khung Cổ Điển từ sớm–giữa trận (Katarina, Nasus, Renata, Samira, Jhin) để tích đủ 275 giây Mê Hoặc.",
    },
    "DA_Wukong19": {
        "champion_id": "DA_Wukong19",
        "cost": 4,
        "commit_group": "gufeng_xayah",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_any_units": ["DA_Xayah19"],
        "condition_vi": "Đồng đội gây đủ 25.000 sát thương khi có Xayah trên sân.",
        "condition_en": "Allies deal 25,000 damage while fielding Xayah.",
        "tip_vi": "Bắt buộc có Xayah trên sân (mở nhanh nhất trong bộ ba Cổ Phong, sau đó mở tiếp Janna & Lee Sin).",
    },
    "DA_Alune19": {
        "champion_id": "DA_Alune19",
        "cost": 4,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_traits_any": [("DA_Heartsteel19", 2), ("DA_Prodigy19", 2)],
        "condition_vi": "Triển khai 4 tướng Heartsteel hoặc Phi Thường khác nhau.",
        "condition_en": "Field 4 unique Heartsteel or Prodigy champions.",
        "tip_vi": "Mở mượt trong khung Heartsteel hoặc 5 Phi Thường.",
    },
    "DA_Jinx19": {
        "champion_id": "DA_Jinx19",
        "cost": 4,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_traits_any": [("DA_IonicSpark19", 2), ("DA_Hitmaker19", 2)],
        "condition_vi": "Trang bị 3 đồ trên 1 tướng Ionic Spark hoặc Hitmaker.",
        "condition_en": "Equip 3 items on an Ionic Spark or Hitmaker champion.",
        "tip_vi": "Ghép đủ 3 đồ cho Yunara/Lux/Lucian/Senna/Tristana là mở ngay Jinx ở Stage 3–4.",
    },
    "DA_Kayle19": {
        "champion_id": "DA_Kayle19",
        "cost": 4,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_traits_any": [("DA_Pentakill19", 2), ("DA_Swiftstriker19", 2)],
        "condition_vi": "Triển khai 4 tướng Pentakill hoặc Tốc Kích khác nhau.",
        "condition_en": "Field 4 unique Pentakill or Swiftstriker champions.",
        "tip_vi": "Hợp lệ trong cả bài Pentakill lẫn bài Tốc Kích.",
    },
    "DA_Vayne19": {
        "champion_id": "DA_Vayne19",
        "cost": 4,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_traits_any": [("DA_DemonVision19", 2), ("DA_Trickshot19", 2)],
        "condition_vi": "Đạt 5 cấp sao tướng Rock hoặc Xạ Thuật Sư khác nhau.",
        "condition_en": "5 unique star levels of Rock or Trickshot.",
        "tip_vi": "Kẹp Samira (2v, 3 tộc hệ) sớm để đẩy nhanh mốc mở khóa Vayne.",
    },
    "DA_Yasuo19": {
        "champion_id": "DA_Yasuo19",
        "cost": 4,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_traits_any": [("DA_TrueDamage19", 2), ("DA_Mosher19", 2)],
        "condition_vi": "Đạt 6 cấp sao tướng True Damage hoặc Đồ Tể khác nhau.",
        "condition_en": "6 unique star levels of True Damage or Slayer champions.",
        "tip_vi": "Mở tự nhiên khi chơi True Damage hoặc Đồ Tể.",
    },
    "DA_Zac19": {
        "champion_id": "DA_Zac19",
        "cost": 4,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_traits_any": [("DA_OceanSong19", 2), ("DA_Juggernaut19", 2)],
        "condition_vi": "Triển khai 5 tướng Beach Pop hoặc Dũng Sĩ khác nhau.",
        "condition_en": "5 unique Beach Pop or Juggernaut champions.",
        "tip_vi": "Rất hợp bài Dũng Sĩ hoặc Beach Pop — cần Vương Miện Hoàng Gia.",
    },
    # --- 3-cost Unlocks ---
    "DA_Evelynn19": {
        "champion_id": "DA_Evelynn19",
        "cost": 3,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_traits_any": [("DA_KDA19", 2), ("DA_Renegade19", 2)],
        "condition_vi": "Triển khai 3 tướng K/DA hoặc Ngoại Đạo khác nhau.",
        "condition_en": "3 unique K/DA or Renegade champions.",
        "tip_vi": "Kẹp sớm Samira giúp đẩy nhanh mở khóa Evelynn.",
    },
    "DA_Tibbers19": {
        "champion_id": "DA_Tibbers19",
        "cost": 3,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_any_units": ["DA_Annie19"],
        "condition_vi": "Sở hữu Annie 2 sao mang ít nhất 1 trang bị.",
        "condition_en": "2-star Annie holding 1 item.",
        "tip_vi": "Cần Annie 2★ cầm 1 đồ (dễ mở trong Ionic Spark, Pháp Sư hoặc Vệ Sĩ kẹp Annie).",
    },
    # --- 2-cost & 1-cost Unlocks ---
    "DA_Ashe19": {
        "champion_id": "DA_Ashe19",
        "cost": 2,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_traits_any": [("DA_OceanSong19", 2)],
        "condition_vi": "1 tướng Beach Pop mang 2 trang bị.",
        "condition_en": "A Beach Pop champion with 2 items.",
        "tip_vi": "Mở ngay từ vòng quái PvE đầu trận bằng Zoe/Taric/Renekton cầm 2 đồ để def máu.",
    },
    "DA_Samira19": {
        "champion_id": "DA_Samira19",
        "cost": 2,
        "commit_group": "trait_gated",
        "is_hard_commit": False,
        "level_required": 0,
        "requires_traits_any": [("DA_Virtuosos19", 1), ("DA_Renegade19", 1), ("DA_Trickshot19", 1)],
        "condition_vi": "Trang bị 2 đồ lên 1 tướng Cổ Điển, Ngoại Đạo hoặc Xạ Thuật Sư.",
        "condition_en": "2 items on a Classical, Renegade, or Trickshot champion.",
        "tip_vi": "Cầu nối 3 tộc hệ siêu giá trị để mở tiếp Evelynn & Vayne.",
    },
    "DA_Seraphine19_Indie": {
        "champion_id": "DA_Seraphine19_Indie",
        "cost": 2,
        "commit_group": "seraphine_reroll",
        "is_hard_commit": True,
        "level_required": 0,
        "condition_vi": "Đổi lại cửa hàng 4 lần trước Vòng Đi Chợ Giai Đoạn 2.",
        "condition_en": "Reroll 4 times before Stage 2 Carousel.",
        "tip_vi": "Bắt buộc xả 4 lần roll ở Stage 2 trước đi chợ — chỉ dành riêng cho bài Reroll Seraphine/1 vàng, không kẹp vào bài Fast 8/9.",
    },
    "DA_Kobuko19": {
        "champion_id": "DA_Kobuko19",
        "cost": 1,
        "commit_group": "hyperpop",
        "is_hard_commit": True,
        "level_required": 0,
        "requires_traits_any": [("DA_GlitterBomb19", 2)],
        "condition_vi": "Ziggs 2 sao mang 1 trang bị.",
        "condition_en": "2-star Ziggs with 1 item.",
        "tip_vi": "Tướng mở chuỗi Hyperpop đầu trận — mở Kobuko → Lulu/Tristana → Teemo.",
    },
    "DA_Lulu19": {
        "champion_id": "DA_Lulu19",
        "cost": 2,
        "commit_group": "hyperpop",
        "is_hard_commit": True,
        "level_required": 0,
        "requires_traits_any": [("DA_GlitterBomb19", 2)],
        "condition_vi": "Tướng Hyperpop tung chiêu 10 lần khi tộc Hyperpop đang kích hoạt.",
        "condition_en": "Have your Hyperpop champions cast 10 times with the trait active.",
        "tip_vi": "Bắt buộc kích Hyperpop sớm (Ziggs + Kobuko) — kỹ năng Lulu kế thừa hiệu ứng đồ (Quỷ Thư, Trượng Hư Vô, Cung Xanh).",
    },
    "DA_Tristana19": {
        "champion_id": "DA_Tristana19",
        "cost": 2,
        "commit_group": "hyperpop",
        "is_hard_commit": True,
        "level_required": 0,
        "requires_traits_any": [("DA_GlitterBomb19", 2)],
        "condition_vi": "Đạt 5 lần hạ gục khi tộc Hyperpop đang kích hoạt.",
        "condition_en": "Get 5 kills with Hyperpop active.",
        "tip_vi": "Cần kích Hyperpop từ sớm để mở khóa Tristana và tích Phấn Khích lên Teemo.",
    },
}

# Official 40 Set 19 Collab Preset Champion Groups (Sona always has Collab once unlocked).
_RAW_COLLAB_GROUPS: list[list[str]] = [
    ["DA_Taric19", "DA_Camille19", "DA_Ezreal19", "DA_Senna19", "DA_Tibbers19", "DA_DrMundo19"],
    ["DA_Gnar19", "DA_Camille19", "DA_Nasus19", "DA_Yuumi19", "DA_Shyvana19"],
    ["DA_Kennen19", "DA_Sett19", "DA_Karthus19", "DA_Bard19", "DA_Evelynn19", "DA_TwistedFate19"],
    ["DA_Lillia19", "DA_Karthus19", "DA_Camille19", "DA_Braum19", "DA_Aurora19"],
    ["DA_Taric19", "DA_Kayn19", "DA_RenataGlasc19", "DA_Bard19", "DA_Shyvana19"],
    ["DA_Gnar19", "DA_Kennen19", "DA_Gragas19", "DA_Amumu19", "DA_Aurora19"],
    ["DA_Kayn19", "DA_Varus19", "DA_Karthus19", "DA_Illaoi19", "DA_Tibbers19", "DA_Graves19"],
    ["DA_Elise19", "DA_Kayn19", "DA_Karthus19", "DA_Malzahar19", "DA_Jhin19"],
    ["DA_Sett19", "DA_Yunara19", "DA_Qiyana19", "DA_Braum19", "DA_Xayah19"],
    ["DA_Kennen19", "DA_Gnar19", "DA_Ezreal19", "DA_RenataGlasc19", "DA_Evelynn19", "DA_Locke19"],
    ["DA_Kayn19", "DA_Yunara19", "DA_Nasus19", "DA_Senna19", "DA_Evelynn19", "DA_Nunu19"],
    ["DA_Gnar19", "DA_Yunara19", "DA_Gragas19", "DA_Qiyana19", "DA_Syndra19", "DA_Vladimir19"],
    ["DA_Varus19", "DA_Zoe19", "DA_Nasus19", "DA_Bard19", "DA_Draven19"],
    ["DA_Elise19", "DA_Gnar19", "DA_Gragas19", "DA_Qiyana19", "DA_Ezreal19", "DA_Jinx19"],
    ["DA_Katarina19", "DA_Lux19", "DA_Renekton19", "DA_KSante19", "DA_Evelynn19", "DA_Rell19"],
    ["DA_Lillia19", "DA_Illaoi19", "DA_RenataGlasc19", "DA_Briar19", "DA_Mel19"],
    ["DA_Katarina19", "DA_Zoe19", "DA_Gragas19", "DA_Malzahar19", "DA_Garen19"],
    ["DA_Lillia19", "DA_Sett19", "DA_RenataGlasc19", "DA_Draven19", "DA_Jinx19", "DA_Vi19"],
    ["DA_Lillia19", "DA_Ezreal19", "DA_Renekton19", "DA_Malzahar19", "DA_Jinx19", "DA_Zeri19"],
    ["DA_Katarina19", "DA_Yunara19", "DA_Renekton19", "DA_Draven19", "DA_19_Ahri"],
    ["DA_Katarina19", "DA_Taric19", "DA_Karthus19", "DA_Galio19", "DA_Xayah19"],
    ["DA_Sett19", "DA_Zoe19", "DA_RenataGlasc19", "DA_Senna19", "DA_Tibbers19", "DA_Rell19"],
    ["DA_Yunara19", "DA_Zoe19", "DA_Illaoi19", "DA_KSante19", "DA_Jhin19"],
    ["DA_Varus19", "DA_Lux19", "DA_Renekton19", "DA_Braum19", "DA_Garen19"],
    ["DA_Sett19", "DA_Gragas19", "DA_Karthus19", "DA_Briar19", "DA_Yuumi19"],
    ["DA_Lillia19", "DA_Lux19", "DA_Qiyana19", "DA_Bard19", "DA_Yorick19"],
    ["DA_Elise19", "DA_Gragas19", "DA_RenataGlasc19", "DA_Draven19", "DA_Graves19"],
    ["DA_Gnar19", "DA_Taric19", "DA_Illaoi19", "DA_Malzahar19", "DA_19_Ahri"],
    ["DA_Katarina19", "DA_Varus19", "DA_Illaoi19", "DA_Senna19", "DA_Tibbers19", "DA_TwistedFate19"],
    ["DA_Elise19", "DA_Zoe19", "DA_Nasus19", "DA_Braum19", "DA_Yone19"],
    ["DA_Taric19", "DA_Varus19", "DA_Qiyana19", "DA_Briar19", "DA_Vayne19", "DA_MissFortune19"],
    ["DA_Lillia19", "DA_Yunara19", "DA_Ezreal19", "DA_Galio19", "DA_Garen19"],
    ["DA_Gnar19", "DA_Gragas19", "DA_Renekton19", "DA_KSante19", "DA_Mel19"],
    ["DA_Kennen19", "DA_Karthus19", "DA_Renekton19", "DA_Draven19", "DA_Yone19"],
    ["DA_Sett19", "DA_Varus19", "DA_Nasus19", "DA_Malzahar19", "DA_Aurora19"],
    ["DA_Kennen19", "DA_Zoe19", "DA_Lux19", "DA_Galio19", "DA_Evelynn19", "DA_DrMundo19"],
    ["DA_Katarina19", "DA_Lillia19", "DA_Karthus19", "DA_Syndra19", "DA_Jinx19", "DA_Nunu19"],
    ["DA_Kayn19", "DA_RenataGlasc19", "DA_Renekton19", "DA_Braum19", "DA_Evelynn19", "DA_DrMundo19"],
    ["DA_Zoe19", "DA_Camille19", "DA_Illaoi19", "DA_Bard19", "DA_Xayah19"],
    ["DA_Elise19", "DA_Karthus19", "DA_Qiyana19", "DA_KSante19", "DA_19_Ahri"],
]

# Proven Level 9 Smeech Unlock Blueprints (0 emblems required, mathematically verified >=9 non-unique traits).
SMEECH_PROVEN_BLUEPRINTS: list[dict[str, Any]] = [
    {
        "id": "smeech-jazz-fusion",
        "name": "Jazz Fusion · Mở Khóa Smeech Siêu Mượt",
        "archetype": "Jazz · Ionic Spark · Pháp Sư",
        "unlock_board": [
            "DA_Jinx19",
            "DA_Mel19",
            "DA_Shyvana19",
            "DA_Yuumi19",
            "DA_Braum19",
            "DA_Galio19",
            "DA_Annie19",
            "DA_Lucian19",
            "DA_Bard19",
        ],
        "swap_out": "DA_Bard19",
        "unlock_star_levels": {
            "DA_Jinx19": 2,
            "DA_Mel19": 2,
            "DA_Shyvana19": 2,
            "DA_Yuumi19": 2,
            "DA_Braum19": 2,
            "DA_Galio19": 2,
            "DA_Annie19": 2,
            "DA_Lucian19": 1,
            "DA_Bard19": 1,
        },
        "star_levels": {
            "DA_Jinx19": 2,
            "DA_Mel19": 2,
            "DA_Shyvana19": 2,
            "DA_Yuumi19": 2,
            "DA_Braum19": 2,
            "DA_Galio19": 2,
            "DA_Annie19": 2,
            "DA_Lucian19": 2,
            "DA_Smeech19": 2,
        },
        "star_requirement_summary": "Không yêu cầu cấp sao mở khóa: Chỉ cần đủ 9/9 tộc/hệ ở Cấp 9 (tướng kẹp 1★ như Lucian/Bard vẫn mở Smeech ngay!)",
        "final_board": [
            "DA_Jinx19",
            "DA_Mel19",
            "DA_Shyvana19",
            "DA_Yuumi19",
            "DA_Braum19",
            "DA_Galio19",
            "DA_Annie19",
            "DA_Lucian19",
            "DA_Smeech19",
        ],
        "core_items": {
            "DA_Smeech19": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
            "DA_Jinx19": ["DA_GuinsoosRageblade", "DA_InfinityEdge", "DA_LastWhisper"],
            "DA_Mel19": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
            "DA_Braum19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
        },
        "roadmap": [
            "Stage 2–4: Giữ khung Jazz + Hát Chính + Illbeats (Lucian, Galio, Annie, Braum), ghép sẵn 3 đồ trên tướng Ionic/Hitmaker để mở Jinx.",
            "Cấp 8: Chỉ riêng 8 tướng (Jinx, Mel, Shyvana, Yuumi, Braum, Galio, Annie, Lucian) đã kích đủ 9 tộc/hệ không duy nhất!",
            "Cấp 9: Thêm Bard (3 Jazz) đánh 1 vòng để mở khóa Smeech trong cửa hàng, sau đó thay Bard bằng Smeech.",
        ],
    },
    {
        "id": "smeech-ahri-groove",
        "name": "Ahri Jazz · Vệ Sĩ Mở Khóa Smeech (9/9 Hệ 1★)",
        "archetype": "Jazz · Vệ Sĩ · Biên Đạo",
        "unlock_board": [
            "DA_Galio19",
            "DA_KSante19",
            "DA_Swain19",
            "DA_Garen19",
            "DA_Leona19",
            "DA_Lucian19",
            "DA_Neeko19",
            "DA_19_Ahri",
            "DA_Mel19",
        ],
        "swap_out": "DA_Neeko19",
        "unlock_star_levels": {
            "DA_Galio19": 2,
            "DA_KSante19": 2,
            "DA_Swain19": 2,
            "DA_Garen19": 2,
            "DA_Leona19": 2,
            "DA_Lucian19": 1,
            "DA_Neeko19": 1,
            "DA_19_Ahri": 2,
            "DA_Mel19": 1,
        },
        "star_levels": {
            "DA_Galio19": 2,
            "DA_KSante19": 2,
            "DA_Swain19": 2,
            "DA_Garen19": 2,
            "DA_Leona19": 2,
            "DA_Lucian19": 2,
            "DA_19_Ahri": 2,
            "DA_Mel19": 2,
            "DA_Smeech19": 2,
        },
        "star_requirement_summary": "Không yêu cầu cấp sao mở khóa: Kẹp Neeko 1★ + Lucian 1★ + Mel 1★ vẫn chạm chuẩn 9/9 tộc/hệ mở Smeech!",
        "final_board": [
            "DA_Galio19",
            "DA_KSante19",
            "DA_Swain19",
            "DA_Garen19",
            "DA_Leona19",
            "DA_Lucian19",
            "DA_19_Ahri",
            "DA_Mel19",
            "DA_Smeech19",
        ],
        "core_items": {
            "DA_Smeech19": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
            "DA_19_Ahri": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
            "DA_Garen19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
            "DA_Leona19": ["DA_WarmogsArmor", "DA_ProtectorsVow", "DA_IonicSpark"],
        },
        "roadmap": [
            "Stage 2–4: Đánh khung Vệ Sĩ + Jazz + Pháp Sư (K'Sante, Galio, Swain, Lucian, Ahri, Leona, Garen) cực trâu với 5 Tank tuyến trước.",
            "Cấp 9 (không cần 5 vàng!): Kẹp Neeko (kích 3 K/DA cùng Ahri + Leona và 2 Encore cùng Lucian) + Mel (R&B + Pháp Sư) chạm đúng 9/9 tộc/hệ không duy nhất!",
            "Mua Smeech xong thay Neeko → Smeech (khi Ahri/Leona đã đủ 3★ K/DA) hoặc thay Mel → Smeech.",
        ],
    },
    {
        "id": "smeech-zeri-disco",
        "name": "Zeri Fast 9 · Không Cần Tướng 5 Vàng Để Mở Smeech",
        "archetype": "Fast 9 · Jazz · Tốc Kích",
        "unlock_board": [
            "DA_Galio19",
            "DA_Illaoi19",
            "DA_Jax19",
            "DA_KSante19",
            "DA_Lucian19",
            "DA_Bard19",
            "DA_Senna19",
            "DA_Yuumi19",
            "DA_Mel19",
        ],
        "swap_out": "DA_Mel19",
        "unlock_star_levels": {
            "DA_Galio19": 2,
            "DA_Illaoi19": 2,
            "DA_Jax19": 1,
            "DA_KSante19": 2,
            "DA_Lucian19": 2,
            "DA_Bard19": 1,
            "DA_Senna19": 2,
            "DA_Yuumi19": 1,
            "DA_Mel19": 1,
        },
        "star_levels": {
            "DA_Galio19": 2,
            "DA_Illaoi19": 2,
            "DA_Jax19": 2,
            "DA_KSante19": 2,
            "DA_Lucian19": 2,
            "DA_Bard19": 2,
            "DA_Zeri19": 2,
            "DA_Rell19": 2,
            "DA_Smeech19": 2,
        },
        "star_requirement_summary": "Không yêu cầu cấp sao mở khóa: Dàn kẹp 1★ (Jax/Bard/Yuumi/Mel) đủ kích 9/9 tộc/hệ ở Cấp 9 → xoay Zeri 2★ + Rell 2★ + Smeech 2★",
        "final_board": [
            "DA_Galio19",
            "DA_Illaoi19",
            "DA_Jax19",
            "DA_KSante19",
            "DA_Lucian19",
            "DA_Bard19",
            "DA_Zeri19",
            "DA_Rell19",
            "DA_Smeech19",
        ],
        "core_items": {
            "DA_Smeech19": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
            "DA_Zeri19": ["DA_SpearOfShojin", "DA_InfinityEdge", "DA_LastWhisper"],
            "DA_Rell19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
        },
        "roadmap": [
            "Stage 2–4: Dùng Lucian hoặc Senna cầm hộ đồ Zeri; Galio/K'Sante/Illaoi giữ dàn tank. Tích tiền lên thẳng Cấp 9.",
            "Cấp 9 (chưa cần 5 vàng!): 9 tướng Galio, Illaoi, Jax, K'Sante, Lucian, Bard, Senna, Yuumi, Mel kích đúng 9 tộc/hệ không duy nhất!",
            "Sau khi mua Smeech: Thay Mel → Smeech, nâng cấp dần Senna → Zeri 2★ và Illaoi/Jax → Rell / Dr. Mundo / Pyke theo bài Exodia Fast 9.",
        ],
    },
    {
        "id": "smeech-classical-vlad",
        "name": "Cổ Điển Vladimir/Jhin · Kẹp Senna Mở Smeech",
        "archetype": "Cổ Điển · Pháp Sư · Jazz",
        "unlock_board": [
            "DA_Vladimir19",
            "DA_Jhin19",
            "DA_Thresh19",
            "DA_Mel19",
            "DA_Galio19",
            "DA_KSante19",
            "DA_Lucian19",
            "DA_Nasus19",
            "DA_Senna19",
        ],
        "swap_out": "DA_Senna19",
        "unlock_star_levels": {
            "DA_Vladimir19": 2,
            "DA_Jhin19": 2,
            "DA_Thresh19": 2,
            "DA_Mel19": 2,
            "DA_Galio19": 2,
            "DA_KSante19": 2,
            "DA_Lucian19": 1,
            "DA_Nasus19": 2,
            "DA_Senna19": 1,
        },
        "star_levels": {
            "DA_Vladimir19": 2,
            "DA_Jhin19": 2,
            "DA_Thresh19": 2,
            "DA_Mel19": 2,
            "DA_Galio19": 2,
            "DA_KSante19": 2,
            "DA_Lucian19": 2,
            "DA_Nasus19": 2,
            "DA_Smeech19": 2,
        },
        "star_requirement_summary": "Không yêu cầu cấp sao mở khóa: Chỉ cần kẹp thêm Senna 1★ + Lucian 1★ kích đủ 9/9 tộc/hệ ở Cấp 9",
        "final_board": [
            "DA_Vladimir19",
            "DA_Jhin19",
            "DA_Thresh19",
            "DA_Mel19",
            "DA_Galio19",
            "DA_KSante19",
            "DA_Lucian19",
            "DA_Nasus19",
            "DA_Smeech19",
        ],
        "core_items": {
            "DA_Smeech19": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
            "DA_Vladimir19": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
            "DA_Jhin19": ["DA_InfinityEdge", "DA_LastWhisper", "DA_Deathblade"],
            "DA_Thresh19": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
        },
        "roadmap": [
            "Stage 2–4: Mở Cổ Điển sớm (Nasus, Renata/Samira, Jhin) để tích 275s Mê Hoặc mở Thresh; xếp solo 1 tank 1 vòng để mở Vladimir.",
            "Cấp 9: Kẹp sẵn Senna (hoặc Miss Fortune/Xayah) đi cùng Lucian để kích Hitmaker làm tộc/hệ thứ 9 (Cổ Điển, Pháp Sư, Encore, Hát Chính, R&B, Jazz, Heartsteel, Vệ Sĩ, Hitmaker).",
            "Mua Smeech xong thay ngay Senna → Smeech (nhớ giữ Lucian trên sân giữ Jazz & Encore).",
        ],
    },
]

# Major unlockable targets surfaced in the Unlock & Special Comp Planner UI.
UNLOCK_PLANNER_TARGETS: list[dict[str, Any]] = [
    {
        "id": "smeech",
        "champion_id": "DA_Smeech19",
        "name": "Mở Khóa Smeech (7 vàng)",
        "short_label": "Smeech · 9 Tộc/Hệ",
        "category": "7cost",
        "badge": "7 Vàng · Cấp 9",
        "condition_vi": "Cấp 9 + Kích hoạt từ 9 tộc/hệ không phải duy nhất trở lên cùng lúc.",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "sona_collab",
        "champion_id": "DA_Sona19",
        "name": "Đội Hình Collab → Mở Khóa Sona (7 vàng)",
        "short_label": "Collab → Sona",
        "category": "7cost",
        "badge": "7 Vàng · Cấp 10 · 40 Nhóm Collab",
        "condition_vi": "Cấp 10 + Tướng Collab được truyền cảm hứng 20 lần trong giao tranh người chơi.",
        "supports_emblems": True,
        "supports_collab": True,
    },
    {
        "id": "baron",
        "champion_id": "DA_BaronNashor19",
        "name": "Mở Khóa Baron Nashor (7 vàng)",
        "short_label": "Baron Nashor · Malzahar",
        "category": "7cost",
        "badge": "7 Vàng · 2 Slot",
        "condition_vi": "Thu thập đủ 5 nhạc cụ Baron + Malzahar mạnh nhất gây 60.000 sát thương.",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "rakan",
        "champion_id": "DA_Rakan19",
        "name": "Mở Khóa Rakan (7 vàng)",
        "short_label": "Rakan · Boy Band",
        "category": "7cost",
        "badge": "7 Vàng · Cấp 8+",
        "condition_vi": "Thắng 4 giao tranh liên tiếp ở Cấp 8+ HOẶC Thua 3 giao tranh liên tiếp ở Cấp 8+.",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "mordekaiser",
        "champion_id": "DA_Mordekaiser19",
        "name": "Mở Khóa Mordekaiser (Pentakill)",
        "short_label": "Mordekaiser · Pentakill",
        "category": "5cost",
        "badge": "5 Vàng · Pentakill",
        "condition_vi": "9 cấp sao tướng Pentakill khác nhau (chơi Pentakill từ đầu, KHÔNG ghép Hyperpop/Teemo).",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "teemo",
        "champion_id": "DA_Teemo19",
        "name": "Mở Khóa Teemo (Hyperpop)",
        "short_label": "Teemo · Hyperpop",
        "category": "5cost",
        "badge": "5 Vàng · Hyperpop",
        "condition_vi": "Thu thập 900 Phấn Khích Hyperpop (chơi Hyperpop từ Stage 2, KHÔNG ghép Pentakill/Mordekaiser).",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "gwen",
        "champion_id": "DA_Gwen19",
        "name": "Mở Khóa Gwen (Ionic Spark)",
        "short_label": "Gwen · Ionic Spark",
        "category": "5cost",
        "badge": "5 Vàng · Ionic Spark",
        "condition_vi": "Người hâm mộ Ionic Spark cổ vũ 250 lần.",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "taliyah",
        "champion_id": "DA_Taliyah19",
        "name": "Mở Khóa Taliyah (Beach Pop)",
        "short_label": "Taliyah · Beach Pop",
        "category": "5cost",
        "badge": "5 Vàng · Beach Pop",
        "condition_vi": "1 tướng thuộc mỗi bậc giá (1–5 vàng) bắt đầu trong ô Beach Pop.",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "akali_kda",
        "champion_id": "DA_AkaliKDA19",
        "name": "Mở Khóa Akali K/DA",
        "short_label": "Akali K/DA",
        "category": "5cost",
        "badge": "5 Vàng · 12★ K/DA",
        "condition_vi": "12 cấp sao tướng K/DA khác nhau khi CHƯA mở khóa Akali True Damage.",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "akali_td",
        "champion_id": "DA_Akali_TrueDamage19",
        "name": "Mở Khóa Akali True Damage",
        "short_label": "Akali True Damage",
        "category": "5cost",
        "badge": "5 Vàng · 320 Bling",
        "condition_vi": "Kiếm 320 Hào Nhoáng True Damage khi CHƯA mở khóa Akali K/DA.",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "gufeng",
        "champion_id": "DA_Janna19",
        "name": "Bộ Ba Cổ Phong (Xayah → Ngộ Không / Janna / Lee Sin)",
        "short_label": "Cổ Phong · Xayah",
        "category": "5cost",
        "badge": "Cổ Phong · Cần Xayah",
        "condition_vi": "Triển khai Xayah: 25k sát thương (Ngộ Không) → 25 lợi tức (Janna) → 40 sát thương Linh Thú (Lee Sin).",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "thresh",
        "champion_id": "DA_Thresh19",
        "name": "Mở Khóa Thresh (Cổ Điển)",
        "short_label": "Thresh · Cổ Điển",
        "category": "4cost",
        "badge": "4 Vàng · 275s Mê Hoặc",
        "condition_vi": "Kẻ địch bị Mê Hoặc 275 giây bởi tướng Cổ Điển.",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "aphelios",
        "champion_id": "DA_Aphelios19",
        "name": "Mở Khóa Aphelios (Heartsteel)",
        "short_label": "Aphelios · Heartsteel",
        "category": "5cost",
        "badge": "5 Vàng · Alune/Yone 2★",
        "condition_vi": "Sở hữu Alune 2 sao hoặc Yone 2 sao trên bàn đấu.",
        "supports_emblems": True,
        "supports_collab": False,
    },
    {
        "id": "seraphine",
        "champion_id": "DA_Seraphine19_Indie",
        "name": "Mở Khóa Seraphine Reroll (Indie)",
        "short_label": "Seraphine · Reroll 1v",
        "category": "4cost",
        "badge": "2 Vàng · Roll Stage 2",
        "condition_vi": "Đổi lại cửa hàng 4 lần trước Vòng Đi Chợ Stage 2 → hack tướng 1 vàng 3★ (mốc 1 & 4 tướng 3★).",
        "supports_emblems": True,
        "supports_collab": False,
    },
]


def is_non_unique_trait(trait: Trait) -> bool:
    """Return True if trait counts toward Smeech's '9 non-unique traits' unlock requirement."""
    tid_low = (trait.id or "").lower()
    if any(
        tok in tid_low
        for tok in ("uniquetrait", "indietrait", "risingstar", "superstar", "mysticinstrument")
    ):
        return False
    bps = trait.breakpoints or []
    if not bps:
        return False
    return not (len(bps) == 1 and bps[0] == 1)


def _active_bp(breakpoints: list[int], count: int) -> int | None:
    best: int | None = None
    for bp in sorted(breakpoints):
        if count >= bp:
            best = bp
    return best


def count_active_non_unique_traits(
    champ_ids: list[str],
    emblem_trait_counts: Counter[str],
    catalog: CatalogProtocol,
    extra_collab_ids: set[str] | None = None,
) -> list[CompTraitSummary]:
    """Return active non-unique trait summaries for a board + emblems (+ optional lobby Collab units)."""
    unique_ids = list(dict.fromkeys(cid for cid in champ_ids if cid in catalog.champions))
    counts: Counter[str] = Counter()
    collab_set = extra_collab_ids or set()
    for cid in unique_ids:
        tr_list = list(catalog.champions[cid].traits)
        if cid in collab_set and "DA_Collab19" not in tr_list:
            tr_list.append("DA_Collab19")
        for tid in tr_list:
            counts[tid] += 1

    for tid, e_cnt in emblem_trait_counts.items():
        if e_cnt <= 0:
            continue
        non_native = sum(1 for cid in unique_ids if tid not in catalog.champions[cid].traits)
        eff = min(e_cnt, non_native)
        if eff > 0:
            counts[tid] += eff

    active: list[CompTraitSummary] = []
    for tid, cnt in counts.items():
        tr = catalog.traits.get(tid)
        if tr is None or not is_non_unique_trait(tr):
            continue
        bp = _active_bp(tr.breakpoints or [], cnt)
        if bp is not None:
            active.append(
                CompTraitSummary(
                    id=tid,
                    name=tr.name_vi or tr.name or tid,
                    count=cnt,
                    active_breakpoint=bp,
                    breakpoints=list(tr.breakpoints or []),
                    icon_url=tr.icon_url,
                    online_icon_url=tr.online_icon_url or "",
                )
            )
    active.sort(key=lambda t: (-(t.active_breakpoint or 0), -t.count, t.name))
    return active


def get_hard_commit_groups(champ_ids: list[str]) -> dict[str, list[str]]:
    """Map active hard early-game commit group -> champion IDs belonging to that group on board."""
    groups: dict[str, list[str]] = {}
    for cid in champ_ids:
        rule = SET19_UNLOCK_RULES.get(cid)
        if rule and rule.get("is_hard_commit"):
            grp = str(rule["commit_group"])
            groups.setdefault(grp, []).append(cid)
    return groups


def can_add_unit_unlock_safe(
    cand_id: str,
    current_board: list[str],
    emblem_trait_counts: Counter[str],
    target_level: int,
    catalog: CatalogProtocol,
    *,
    allow_targets: set[str] | None = None,
    allow_collab_ids: set[str] | None = None,
    strict_final: bool = False,
) -> bool:
    """Check whether adding cand_id to current_board respects Set 19 unlock rules & avoids conflicts."""
    rule = SET19_UNLOCK_RULES.get(cand_id)
    if rule is None:
        return True

    allowed_targets = allow_targets or set()
    collab_ids = allow_collab_ids or set()
    board_after = list(dict.fromkeys(list(current_board) + [cand_id]))
    board_set = set(board_after)

    # 1. Explicit game-code mutual exclusion (e.g. K/DA Akali vs True Damage Akali)
    for excl in rule.get("exclusive_with", ()):
        if excl in board_set:
            return False

    # 2. Hard early-game commitment group mutual exclusion (e.g. Pentakill Mordekaiser vs Hyperpop Teemo!)
    cand_grp = str(rule.get("commit_group") or "")
    if rule.get("is_hard_commit"):
        existing_groups = get_hard_commit_groups([x for x in current_board if x != cand_id])
        for ex_grp in existing_groups:
            if ex_grp != cand_grp:
                return False

    # 3. Special 7-cost / Stage-2 quest guards (never randomly pulled as generic filler)
    if cand_id in ("DA_Smeech19", "DA_Sona19", "DA_BaronNashor19", "DA_Rakan19", "DA_Seraphine19_Indie"):
        if cand_id not in allowed_targets:
            # Allow in pre-built meta comps only if already natively satisfied
            if cand_id == "DA_Smeech19":
                if target_level < 9:
                    return False
                if strict_final:
                    nu = count_active_non_unique_traits(board_after, emblem_trait_counts, catalog, collab_ids)
                    if len(nu) < 9:
                        return False
                else:
                    return False
            elif cand_id == "DA_Sona19":
                if not collab_ids or target_level < 10:
                    return False
            elif cand_id == "DA_BaronNashor19":
                if "DA_Malzahar19" not in board_set:
                    return False
            elif cand_id == "DA_Rakan19":
                if target_level < 8 or not strict_final:
                    return False
            elif cand_id == "DA_Seraphine19_Indie":
                # Only legal inside actual Seraphine reroll meta boards, never added as filler!
                if not strict_final:
                    return False

    # 4. Universal flex unlocks (Pyke, Vladimir, Alistar) are always legal!
    if cand_grp == "flex_universal":
        return True

    # 5. Trait & Unit prerequisite checks
    trait_totals: Counter[str] = Counter()
    for cid in board_after:
        ch = catalog.champions.get(cid)
        if ch:
            for tid in ch.traits:
                trait_totals[tid] += 1
    for tid, e_cnt in emblem_trait_counts.items():
        non_native = sum(1 for x in board_after if x in catalog.champions and tid not in catalog.champions[x].traits)
        trait_totals[tid] += min(e_cnt, non_native)

    req_units = list(rule.get("requires_any_units", ()))
    req_traits = list(rule.get("requires_traits_any", ()))
    or_mode = bool(rule.get("requires_or_mode", False))

    unit_ok = True
    if req_units:
        unit_ok = any(u in board_set for u in req_units)

    trait_ok = True
    if req_traits:
        if strict_final:
            trait_ok = any(trait_totals.get(tid, 0) >= min_cnt for tid, min_cnt in req_traits)
        else:
            # During incremental board construction, allow if the trait is targeted by an emblem OR
            # already has >= 1 native unit on board (or >= 1 other unit with that trait)
            trait_ok = any(
                (tid in emblem_trait_counts)
                or trait_totals.get(tid, 0) >= min(min_cnt, 2)
                for tid, min_cnt in req_traits
            )

    if req_units and req_traits and or_mode:
        if not (unit_ok or trait_ok):
            return False
    else:
        if req_units and not unit_ok:
            return False
        if req_traits and not trait_ok:
            return False

    return True


def check_board_unlock_compatibility(
    champ_ids: list[str],
    emblem_trait_counts: Counter[str],
    target_level: int,
    catalog: CatalogProtocol,
    *,
    allow_targets: set[str] | None = None,
    allow_collab_ids: set[str] | None = None,
) -> tuple[bool, list[str]]:
    """Validate an entire board against all Set 19 unlock rules and return (is_valid, violations_vi)."""
    unique_ids = list(dict.fromkeys(cid for cid in champ_ids if cid in catalog.champions))
    board_set = set(unique_ids)
    violations: list[str] = []

    # 1. K/DA Akali vs True Damage Akali literal mutual exclusion
    if "DA_AkaliKDA19" in board_set and "DA_Akali_TrueDamage19" in board_set:
        violations.append("Không thể mở khóa đồng thời Akali K/DA và Akali True Damage trong cùng 1 trận.")

    # 2. Mutually exclusive hard early-game commit groups (e.g. Pentakill Mordekaiser vs Hyperpop Teemo)
    hard_groups = get_hard_commit_groups(unique_ids)
    if len(hard_groups) >= 2:
        grp_names = [COMMIT_GROUP_LABELS_VI.get(g, g) for g in hard_groups]
        violations.append(
            f"Xung đột lộ trình mở khóa đầu trận giữa {' và '.join(grp_names[:3])} — không thể cùng farm 2 điều kiện mở khóa dọc trong 1 trận."
        )

    # 3. Per-champion unlock prerequisites
    for cid in unique_ids:
        rule = SET19_UNLOCK_RULES.get(cid)
        if rule is None:
            continue
        ok = can_add_unit_unlock_safe(
            cid,
            [x for x in unique_ids if x != cid],
            emblem_trait_counts,
            target_level,
            catalog,
            allow_targets=allow_targets,
            allow_collab_ids=allow_collab_ids,
            strict_final=True,
        )
        if not ok:
            cname = catalog.champions[cid].name
            violations.append(f"Không đủ điều kiện mở khóa {cname}: {rule['condition_vi']}")

    return (len(violations) == 0), list(dict.fromkeys(violations))


def list_collab_groups(catalog: CatalogProtocol) -> list[dict[str, Any]]:
    """Return all 40 official Set 19 Collab groups enriched with champion names & shared traits."""
    groups: list[dict[str, Any]] = []
    for idx, cids in enumerate(_RAW_COLLAB_GROUPS, start=1):
        valid_cids = [cid for cid in cids if cid in catalog.champions]
        names = [catalog.champions[cid].name for cid in valid_cids]
        t_counts: Counter[str] = Counter()
        for cid in valid_cids:
            for tid in catalog.champions[cid].traits:
                tr = catalog.traits.get(tid)
                if tr and is_non_unique_trait(tr):
                    t_counts[tid] += 1
        shared_traits = [
            catalog.traits[tid].name_vi or catalog.traits[tid].name
            for tid, cnt in t_counts.most_common(4)
            if cnt >= 2 and tid in catalog.traits
        ]
        # Highlight highest-cost anchor units for fast scanning
        anchors = sorted(valid_cids, key=lambda c: (-catalog.champions[c].cost, catalog.champions[c].name))
        anchor_names = [catalog.champions[c].name for c in anchors[:2]]
        groups.append(
            {
                "id": idx,
                "label": f"Nhóm #{idx} · {' / '.join(anchor_names)}",
                "champions": valid_cids,
                "champion_names": names,
                "shared_traits": shared_traits,
                "size": len(valid_cids),
            }
        )
    return groups


def export_unlock_catalog(catalog: CatalogProtocol) -> dict[str, Any]:
    """Export complete unlock rules, targets, 40 Collab groups, and Smeech blueprints for API & static JSON."""
    enriched_rules: dict[str, dict[str, Any]] = {}
    for cid, rule in SET19_UNLOCK_RULES.items():
        ch = catalog.champions.get(cid)
        enriched_rules[cid] = {
            **rule,
            "name": ch.name if ch else cid,
            "icon_url": ch.icon_url if ch else "",
            "online_icon_url": ch.online_icon_url if ch else "",
            "traits": list(ch.traits) if ch else [],
        }

    enriched_targets: list[dict[str, Any]] = []
    for tgt in UNLOCK_PLANNER_TARGETS:
        ch = catalog.champions.get(tgt["champion_id"])
        enriched_targets.append(
            {
                **tgt,
                "icon_url": ch.icon_url if ch else "",
                "online_icon_url": ch.online_icon_url if ch else "",
                "cost": ch.cost if ch else 5,
            }
        )

    return {
        "patch": getattr(catalog, "patch", "19.2") or "19.2",
        "hard_commit_groups": sorted(HARD_COMMIT_GROUPS),
        "commit_group_labels": COMMIT_GROUP_LABELS_VI,
        "unlock_rules": enriched_rules,
        "targets": enriched_targets,
        "collab_groups": list_collab_groups(catalog),
        "smeech_blueprints": SMEECH_PROVEN_BLUEPRINTS,
    }


def solve_dynamic_smeech_board(
    emblem_trait_counts: Counter[str],
    catalog: CatalogProtocol,
    anchor_champions: list[str] | None = None,
    target_level: int = 9,
) -> dict[str, Any] | None:
    """Dynamically construct a balanced, unlock-legal Level 9 board with >= 9 active non-unique traits for Smeech."""
    lvl = max(9, min(10, int(target_level or 9)))
    chosen: list[str] = []
    chosen_set: set[str] = set()

    # Seed anchor units if provided
    for cid in anchor_champions or []:
        if cid in catalog.champions and cid not in chosen_set and cid != "DA_Smeech19":
            if can_add_unit_unlock_safe(cid, chosen, emblem_trait_counts, lvl, catalog):
                chosen.append(cid)
                chosen_set.add(cid)

    # Seed the classic high-efficiency Smeech trait bridges if empty:
    # Lucian (Jazz+Hitmaker+Encore), Galio (Jazz+Frontman — Tank), K'Sante (Heartsteel[1!]+Bodyguard — Tank), Mel (R&B[1!]+Arcanist+Encore)
    if not chosen:
        for seed in ("DA_Galio19", "DA_KSante19", "DA_Lucian19", "DA_Mel19"):
            if seed in catalog.champions and seed not in chosen_set and len(chosen) < lvl:
                chosen.append(seed)
                chosen_set.add(seed)

    # Greedily add units that maximize active non-unique traits while maintaining >= 3 true tanks & 100% legal unlocks
    while len(chosen) < lvl:
        rem = lvl - len(chosen)
        cur_nu = count_active_non_unique_traits(chosen, emblem_trait_counts, catalog)
        cur_nu_ids = {t.id for t in cur_nu}
        cur_tanks = sum(1 for cid in chosen if "tank" in (catalog.champions[cid].role or "").lower())
        need_tanks = max(0, 3 - cur_tanks)

        # Current partial trait counts (1 away from activating a non-unique trait!)
        partial: Counter[str] = Counter()
        for cid in chosen:
            for tid in catalog.champions[cid].traits:
                partial[tid] += 1
        for tid, e_cnt in emblem_trait_counts.items():
            non_n = sum(1 for x in chosen if tid not in catalog.champions[x].traits)
            partial[tid] += min(e_cnt, non_n)

        best_cid: str | None = None
        best_score = -1e9
        for ch in catalog.champions.values():
            if ch.id in chosen_set or ch.cost >= 7:
                continue
            # Prefer non-unlockable or easily unlockable units for reliable Smeech unlock boards
            ul = SET19_UNLOCK_RULES.get(ch.id)
            if ul and ul.get("is_hard_commit"):
                continue
            if not can_add_unit_unlock_safe(ch.id, chosen, emblem_trait_counts, lvl, catalog):
                continue

            cand_board = chosen + [ch.id]
            new_nu = count_active_non_unique_traits(cand_board, emblem_trait_counts, catalog)
            gained_traits = len(new_nu) - len(cur_nu)

            # Check how many partial traits this unit moves closer to activation
            progress_pts = 0.0
            for tid in ch.traits:
                tr = catalog.traits.get(tid)
                if tr is None or not is_non_unique_trait(tr) or tid in cur_nu_ids:
                    continue
                min_bp = min(tr.breakpoints or [2])
                if partial.get(tid, 0) + 1 == min_bp - 1:
                    progress_pts += 7.0
                elif partial.get(tid, 0) == 0 and min_bp == 2:
                    progress_pts += 3.0

            is_tank = "tank" in (ch.role or "").lower()
            tank_bonus = 0.0
            if rem <= need_tanks:
                tank_bonus = 90.0 if is_tank else -80.0
            elif need_tanks > 0 and is_tank:
                tank_bonus = 24.0

            # Avoid unlockables slightly when an equal non-unlockable unit gives the same trait gain
            unlock_pen = -6.0 if ul and ul.get("commit_group") != "flex_universal" else 0.0
            cost_pts = {1: 2.0, 2: 5.0, 3: 9.0, 4: 13.0, 5: 16.0}.get(ch.cost, 6.0)
            score = gained_traits * 42.0 + progress_pts + tank_bonus + cost_pts + unlock_pen
            if score > best_score:
                best_score = score
                best_cid = ch.id

        if best_cid is None:
            break
        chosen.append(best_cid)
        chosen_set.add(best_cid)

    active_nu = count_active_non_unique_traits(chosen, emblem_trait_counts, catalog)
    if len(active_nu) < 9:
        return None

    # Pick the best temporary unit to swap out for Smeech after buying him (prefer non-Jazz low-cost/Mel/Senna)
    swap_cands = [
        cid
        for cid in chosen
        if "DA_Jazz19" not in catalog.champions[cid].traits
        and "tank" not in (catalog.champions[cid].role or "").lower()
    ]
    if not swap_cands:
        swap_cands = [cid for cid in chosen if "DA_Jazz19" not in catalog.champions[cid].traits]
    swap_out = sorted(swap_cands, key=lambda c: (catalog.champions[c].cost, c))[0] if swap_cands else chosen[-1]
    final_board = [cid for cid in chosen if cid != swap_out] + ["DA_Smeech19"]

    return {
        "unlock_board": chosen,
        "final_board": final_board,
        "swap_out": swap_out,
        "active_non_unique_traits": active_nu,
        "non_unique_count": len(active_nu),
    }


def solve_collab_sona_boards(
    collab_champ_ids: list[str],
    emblem_trait_counts: Counter[str],
    catalog: CatalogProtocol,
    group_label: str = "",
) -> dict[str, Any]:
    """Build balanced Mid-Game Collab Inspiration board (Lv.8) + Max Cap Sona (Lv.10) for ANY Collab group."""
    collab_set = {cid for cid in collab_champ_ids if cid in catalog.champions and cid != "DA_Sona19"}
    ordered_collab = sorted(
        collab_set,
        key=lambda c: (-catalog.champions[c].cost, catalog.champions[c].name),
    )

    # Pick up to 5 strongest Collab units (activate 5 Collab if >= 5, else 3 Collab)
    use_collab = ordered_collab[:5]
    chosen_lv8: list[str] = list(use_collab)
    chosen_set = set(chosen_lv8)

    # Fill to Level 8 with balanced True Tanks + high-synergy Carries (100% unlock-legal!)
    while len(chosen_lv8) < 8:
        rem = 8 - len(chosen_lv8)
        cur_tanks = sum(1 for cid in chosen_lv8 if "tank" in (catalog.champions[cid].role or "").lower())
        need_tanks = max(0, 3 - cur_tanks)

        t_counts: Counter[str] = Counter()
        for cid in chosen_lv8:
            for tid in catalog.champions[cid].traits:
                t_counts[tid] += 1

        best_cid: str | None = None
        best_score = -1e9
        for ch in catalog.champions.values():
            if ch.id in chosen_set or ch.cost >= 7:
                continue
            ul = SET19_UNLOCK_RULES.get(ch.id)
            if ul and ul.get("is_hard_commit"):
                continue
            if not can_add_unit_unlock_safe(ch.id, chosen_lv8, emblem_trait_counts, 8, catalog, allow_collab_ids=collab_set):
                continue

            is_tank = "tank" in (ch.role or "").lower()
            syn = 0.0
            for tid in ch.traits:
                tr = catalog.traits.get(tid)
                if tr is None or not is_non_unique_trait(tr):
                    continue
                cur = t_counts.get(tid, 0)
                if cur == 0:
                    continue
                old_bp = _active_bp(tr.breakpoints or [], cur)
                new_bp = _active_bp(tr.breakpoints or [], cur + 1)
                if new_bp is not None and (old_bp is None or new_bp > old_bp):
                    syn += 26.0 + new_bp * 2.0
                else:
                    syn += 7.0
                if tid in emblem_trait_counts:
                    syn += 14.0

            role_bonus = 0.0
            if rem <= need_tanks:
                role_bonus = 140.0 if is_tank else -120.0
            elif need_tanks > 0 and is_tank:
                role_bonus = 60.0
            elif cur_tanks >= 4 and is_tank:
                role_bonus = -30.0

            cost_pts = {1: 8.0, 2: 14.0, 3: 22.0, 4: 34.0, 5: 42.0}.get(ch.cost, 18.0)
            score = syn + role_bonus + cost_pts
            if score > best_score:
                best_score = score
                best_cid = ch.id

        if best_cid is None:
            break
        chosen_lv8.append(best_cid)
        chosen_set.add(best_cid)

    # Build Level 10 Max Cap Sona board: keep best 4 Collab + Sona (5 Collab!) + strong Lv.9-10 Tanks & Carries
    cap_board = list(chosen_lv8)
    cap_set = set(cap_board)
    if "DA_Sona19" in catalog.champions and "DA_Sona19" not in cap_set:
        cap_board.append("DA_Sona19")
        cap_set.add("DA_Sona19")

    # Add 10th slot: top 5-cost flex tank or carry completing board synergies (Rell, Dr. Mundo, Vi, Zeri, Miss Fortune)
    while len(cap_board) < 10:
        cur_tanks = sum(1 for cid in cap_board if "tank" in (catalog.champions[cid].role or "").lower())
        t_counts = Counter()
        for cid in cap_board:
            for tid in catalog.champions[cid].traits:
                t_counts[tid] += 1

        best_cid = None
        best_score = -1e9
        for ch in catalog.champions.values():
            if ch.id in cap_set or ch.cost >= 7 or ch.cost < 4:
                continue
            ul = SET19_UNLOCK_RULES.get(ch.id)
            if ul and ul.get("is_hard_commit"):
                continue
            if not can_add_unit_unlock_safe(
                ch.id, cap_board, emblem_trait_counts, 10, catalog, allow_targets={"DA_Sona19"}, allow_collab_ids=collab_set
            ):
                continue
            is_tank = "tank" in (ch.role or "").lower()
            syn = 0.0
            for tid in ch.traits:
                tr = catalog.traits.get(tid)
                if tr and is_non_unique_trait(tr) and t_counts.get(tid, 0) > 0:
                    old_bp = _active_bp(tr.breakpoints or [], t_counts[tid])
                    new_bp = _active_bp(tr.breakpoints or [], t_counts[tid] + 1)
                    syn += 28.0 if (new_bp and (not old_bp or new_bp > old_bp)) else 8.0
            score = syn + (35.0 if (cur_tanks < 4 and is_tank) else 0.0) + ch.cost * 8.0
            if score > best_score:
                best_score = score
                best_cid = ch.id
        if best_cid is None:
            break
        cap_board.append(best_cid)
        cap_set.add(best_cid)

    # Recommend best Producer (Nhà Sản Xuất) band for Sona on this board
    band_traits = ["DA_KDA19", "DA_Pentakill19", "DA_TrueDamage19", "DA_OceanSong19", "DA_IonicSpark19", "DA_Heartsteel19", "DA_Illbeats19", "DA_Virtuosos19"]
    band_counts = Counter()
    for cid in cap_board:
        for tid in catalog.champions[cid].traits:
            if tid in band_traits:
                band_counts[tid] += 1
    best_band_note = "Chọn Nhà Sản Xuất: K/DA (giảm năng lượng tung chiêu cho Sona) hoặc ban nhạc kích mốc gần nhất trên bàn."
    for tid, cnt in band_counts.most_common():
        tr = catalog.traits.get(tid)
        if not tr:
            continue
        old_bp = _active_bp(tr.breakpoints or [], cnt)
        new_bp = _active_bp(tr.breakpoints or [], cnt + 1)
        if new_bp and (not old_bp or new_bp > old_bp):
            tname = tr.name_vi or tr.name
            best_band_note = f"Chọn Nhà Sản Xuất: {tname} để Sona kích thẳng mốc {new_bp} {tname} (nếu đủ mốc ưu tiên K/DA để giảm năng lượng chiêu)."
            break

    return {
        "group_label": group_label or f"Collab ({len(use_collab)} tướng)",
        "collab_champions": list(use_collab),
        "midgame_board": chosen_lv8,
        "sona_cap_board": cap_board,
        "producer_tip": best_band_note,
    }


__all__ = [
    "COMMIT_GROUP_LABELS_VI",
    "HARD_COMMIT_GROUPS",
    "SET19_UNLOCK_RULES",
    "SMEECH_PROVEN_BLUEPRINTS",
    "UNLOCK_PLANNER_TARGETS",
    "can_add_unit_unlock_safe",
    "check_board_unlock_compatibility",
    "count_active_non_unique_traits",
    "export_unlock_catalog",
    "get_hard_commit_groups",
    "is_non_unique_trait",
    "list_collab_groups",
    "solve_collab_sona_boards",
    "solve_dynamic_smeech_board",
]
