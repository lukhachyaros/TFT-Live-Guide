"""Canonical TFT Set 19 ("Nhạc Hội Muôn Màu") Knowledge Base & Analytical Coaching Engine."""

from __future__ import annotations

from collections import Counter
from typing import Any, Protocol

from .schemas import (
    Champion,
    CoachingTip,
    Comp,
    CompTraitSummary,
    Item,
    MostPlayedEntry,
    PlayerMatch,
    SuggestedComp,
    Trait,
)

SET_NUMBER = 19
SET_NAME_VI = "Nhạc Hội Muôn Màu"

ANTI_HEAL_ITEM_IDS: frozenset[str] = frozenset(
    {"DA_Morellonomicon", "DA_RedBuff", "DA_SunfireCape"}
)
TANK_ITEM_IDS: frozenset[str] = frozenset(
    {
        "DA_GargoyleStoneplate",
        "DA_Crownguard",
        "DA_SpiritVisage",
        "DA_WarmogsArmor",
        "DA_SunfireCape",
        "DA_ProtectorsVow",
        "DA_Evenshroud",
        "DA_SteadfastHeart",
        "DA_BrambleVest",
        "DA_DragonsClaw",
        "DA_IonicSpark",
        "DA_AdaptiveHelm",
    }
)
SLAYER_EARLY_TRAP_ITEMS: frozenset[str] = frozenset(
    {"DA_GuinsoosRageblade", "DA_RedBuff"}
)
SONA_AVOID_ITEMS: frozenset[str] = frozenset(
    {"DA_SpearOfShojin", "DA_NashorsTooth"}
)
KARTHUS_AVOID_ITEMS: frozenset[str] = frozenset(
    {"DA_SpearOfShojin", "DA_BlueBuff"}
)
SHRED_SUNDER_ITEM_IDS: frozenset[str] = frozenset(
    {"DA_IonicSpark", "DA_VoidStaff", "DA_LastWhisper", "DA_Evenshroud"}
)
MANA_REGEN_ITEM_IDS: frozenset[str] = frozenset(
    {"DA_BlueBuff", "DA_SpearOfShojin", "DA_AdaptiveHelm"}
)
CRIT_ITEM_IDS: frozenset[str] = frozenset(
    {"DA_InfinityEdge", "DA_JeweledGauntlet", "DA_StrikersFlail", "DA_HandOfJustice"}
)


class KBCatalogProtocol(Protocol):
    """Minimal catalog interface accepted by Knowledge Base builders and analyzers."""

    patch: str
    set: int
    champions: dict[str, Champion]
    traits: dict[str, Trait]
    items: dict[str, Item]
    augments: dict[str, Any]

    def resolve_champion(self, ref: str) -> Champion | None: ...

    def resolve_item(self, ref: str) -> Item | None: ...

    def resolve_trait(self, ref: str) -> Trait | None: ...


# =============================================================================
# SECTION 1: ITEM META (1.1 CORE CHANGES, 1.2 S/A/B/C TIER LIST, 1.3 RULES)
# =============================================================================

ITEM_META_CHANGES_RAW: list[dict[str, str]] = [
    {
        "item_id": "DA_Bloodthirster",
        "fallback_name": "Huyết Kiếm",
        "summary": "Tăng thêm +15% hút máu toàn phần sau khi kích hoạt khiên (tổng 35% hút máu toàn phần).",
        "verdict": "Tăng sức mạnh lớn — trang bị cốt lõi cho Đấu Sĩ cận chiến",
        "role_hint": "Đấu Sĩ cận chiến (Yone, Viego, Lee Sin, Baron, Smeech)",
    },
    {
        "item_id": "DA_TitansResolve",
        "fallback_name": "Quyền Năng Khổng Lồ",
        "summary": "Khi đạt tối đa cộng dồn cho thêm +15% Máu tối đa và miễn nhiễm hiệu ứng khống chế.",
        "verdict": "Tăng sức mạnh lớn — trụ cột cho Đấu Sĩ cận chiến & Tank tỉ lệ SMPT",
        "role_hint": "Đấu Sĩ cận chiến & Tank tỉ lệ SMPT (Jax, Lillia, Yasuo, Viego)",
    },
    {
        "item_id": "DA_Crownguard",
        "fallback_name": "Vương Miện Hoàng Gia",
        "summary": "Loại bỏ chỉ số SMPT, thay bằng +25% hiệu lực Hồi máu và Lá chắn.",
        "verdict": "Đột biến meta — trang bị lõi hạng S cho mọi Tank hồi máu/lá chắn",
        "role_hint": "Tank lá chắn/hồi máu (Ekko, Amumu, K'Sante, Leona, Thresh, Zac)",
    },
    {
        "item_id": "DA_BlueBuff",
        "fallback_name": "Bùa Xanh",
        "summary": "Loại bỏ SMCK/SMPT, thay bằng +10 Năng lượng khởi điểm và +1 Năng lượng mỗi giây.",
        "verdict": "Hạng S mở giao tranh bùng nổ cho hầu hết chủ lực tung chiêu",
        "role_hint": "Chủ lực phép/kỹ năng (ngoại trừ tộc/tướng tự cộng AS/năng lượng như Zeri, Beach Pop)",
    },
    {
        "item_id": "DA_RabadonsDeathcap",
        "fallback_name": "Mũ Phù Thủy Rabadon",
        "summary": "Mất Khuếch Đại Sát Thương, bù nhẹ chỉ số cơ bản và cộng +15% SMPT từ mọi nguồn.",
        "verdict": "Giảm ưu tiên tổng thể — chỉ mạnh trên tướng thuần SMPT như Karthus, Malzahar, Sona",
        "role_hint": "Pháp Sư thuần chỉ số SMPT (Karthus, Malzahar, Sona)",
    },
    {
        "item_id": "DA_Deathblade",
        "fallback_name": "Kiếm Tử Thần",
        "summary": "Mất Khuếch Đại Sát Thương, bù nhẹ chỉ số cơ bản và cộng +15% SMCK từ mọi nguồn.",
        "verdict": "Giảm ưu tiên tổng thể — chủ yếu vượt trội trên Qiyana hoặc Sona",
        "role_hint": "Qiyana (mạnh hơn Vô Cực Kiếm), Sona 7 vàng",
    },
]

ITEM_TIER_LIST_RAW: dict[str, list[dict[str, str]]] = {
    "S": [
        {
            "item_id": "DA_Morellonomicon",
            "fallback_name": "Quỷ Thư Morello",
            "note": "Giảm hồi máu + đốt máu diện rộng bắt buộc trong meta Tank hồi phục/lá chắn; slam sớm cực linh hoạt.",
        },
        {
            "item_id": "DA_GargoyleStoneplate",
            "fallback_name": "Thú Tượng Thạch Giáp",
            "note": "Trang bị Tank đa dụng số 1 từ Stage 2 đến cuối trận, đặc biệt bùng nổ khi xếp Solo Tank.",
        },
        {
            "item_id": "DA_Crownguard",
            "fallback_name": "Vương Miện Hoàng Gia",
            "note": "+25% hiệu lực Hồi máu & Lá chắn — trang bị lõi cho Ekko, Amumu, K'Sante, Leona, Thresh, Swain.",
        },
        {
            "item_id": "DA_SpiritVisage",
            "fallback_name": "Giáp Tâm Linh",
            "note": "Hồi máu liên tục theo % máu đã mất + giảm sát thương, tạo combo bất tử cùng Vương Miện Hoàng Gia.",
        },
        {
            "item_id": "DA_BlueBuff",
            "fallback_name": "Bùa Xanh",
            "note": "+10 năng lượng & +1 năng lượng/giây — mở chiêu siêu nhanh cho đa số chủ lực (trừ Zeri / Beach Pop).",
        },
        {
            "item_id": "DA_InfinityEdge",
            "fallback_name": "Vô Cực Kiếm",
            "note": "Trang bị sát thương chủ đạo cho Xạ Thủ kỹ năng vật lý, Baron Nashor và cả Sona 7 vàng.",
        },
        {
            "item_id": "DA_JeweledGauntlet",
            "fallback_name": "Găng Bảo Thạch",
            "note": "Khuếch đại chí mạng kỹ năng số 1 cho mọi chủ lực phép xoay bài ở Mùa 19.",
        },
        {
            "item_id": "DA_LastWhisper",
            "fallback_name": "Cung Xanh",
            "note": "Trừ Giáp thiết yếu cho bài sát thương vật lý; ghép sớm giữ chuỗi và flex sang nhiều khung Xạ Thủ.",
        },
    ],
    "A": [
        {
            "item_id": "DA_RedBuff",
            "fallback_name": "Bùa Đỏ",
            "note": "Vừa cộng tốc đánh vừa giảm hồi máu diện rộng; mạnh cho Xạ Thủ nhưng tránh slam sớm trên Đồ Tể.",
        },
        {
            "item_id": "DA_IonicSpark",
            "fallback_name": "Nỏ Sét",
            "note": "Trừ Kháng Phép tuyến trước + giật sát thương khi địch dùng chiêu, giữ chuỗi đầu trận cực tốt cho bài Phép.",
        },
        {
            "item_id": "DA_VoidStaff",
            "fallback_name": "Trượng Hư Vô",
            "note": "Trừ Kháng Phép tầm xa an toàn, cực kỳ giá trị trên Lulu, Aurora, Alune, Malzahar, Yuumi, Taliyah.",
        },
        {
            "item_id": "DA_Bloodthirster",
            "fallback_name": "Huyết Kiếm",
            "note": "35% hút máu toàn phần sau khi kích khiên — đồ sinh tồn bắt buộc cho Đấu Sĩ cận chiến.",
        },
        {
            "item_id": "DA_TitansResolve",
            "fallback_name": "Quyền Năng Khổng Lồ",
            "note": "+15% Máu tối đa & miễn nhiễm khống chế ở mốc tối đa — cực khỏe cho Đấu Sĩ và Tank tỉ lệ SMPT.",
        },
        {
            "item_id": "DA_WarmogsArmor",
            "fallback_name": "Giáp Máu Warmog",
            "note": "Lượng máu thuần lớn giữ máu đầu trận, cộng hưởng mạnh với Giáp Tâm Linh và Vương Miện Hoàng Gia.",
        },
        {
            "item_id": "DA_SpearOfShojin",
            "fallback_name": "Ngọn Giáo Shojin",
            "note": "Hồi năng lượng ổn định theo đòn đánh (tuyệt đối KHÔNG dùng cho Sona và kém tối ưu trên Karthus).",
        },
        {
            "item_id": "DA_GuinsoosRageblade",
            "fallback_name": "Cuồng Đao Guinsoo",
            "note": "Mạnh trên tướng đánh tay dài (Kai'Sa, Vayne, Kayle, Aphelios, Ziggs, Jax); tránh slam sớm cho Đồ Tể.",
        },
        {
            "item_id": "DA_StrikersFlail",
            "fallback_name": "Chùy Đoản Côn",
            "note": "Chí mạng + khuếch đại sát thương mạnh khi đánh vào khiên — khắc chế tốt meta Vương Miện Hoàng Gia.",
        },
    ],
    "B": [
        {
            "item_id": "DA_SunfireCape",
            "fallback_name": "Áo Choàng Lửa",
            "note": "Giảm hồi máu giữ máu Stage 2–3 tốt cho Tank, về cuối trận phủ mục tiêu thua Quỷ Thư Morello và Bùa Đỏ.",
        },
        {
            "item_id": "DA_SteraksGage",
            "fallback_name": "Móng Vuốt Sterak",
            "note": "Khiên lớn + SMCK chống sốc sát thương cho Đấu Sĩ cận chiến (Garen, Graves, Yasuo, Yone, Smeech, Lee Sin).",
        },
        {
            "item_id": "DA_HandOfJustice",
            "fallback_name": "Bàn Tay Công Lý",
            "note": "Hồi phục + chí mạng linh hoạt cho Sát Thủ/Đấu Sĩ (Locke, Graves, Katarina, Akali K/DA, Pyke).",
        },
        {
            "item_id": "DA_RabadonsDeathcap",
            "fallback_name": "Mũ Phù Thủy Rabadon",
            "note": "Mất Khuếch Đại Sát Thương nên tụt hạng; vẫn hữu ích trên tướng thuần SMPT như Karthus, Malzahar, Sona.",
        },
        {
            "item_id": "DA_Deathblade",
            "fallback_name": "Kiếm Tử Thần",
            "note": "Mất Khuếch Đại Sát Thương nên yếu hơn trước; chỉ thật sự nổi bật trên Qiyana (hơn Vô Cực) và Sona.",
        },
        {
            "item_id": "DA_ArchangelsStaff",
            "fallback_name": "Quyền Trượng Thiên Thần",
            "note": "Cần giao tranh kéo dài để tích SMPT; hợp bài Tank siêu trâu hoặc Alune, Renata Glasc, Lillia.",
        },
        {
            "item_id": "DA_ProtectorsVow",
            "fallback_name": "Lời Thề Hộ Vệ",
            "note": "Đẩy năng lượng khởi điểm giúp Tank tung chiêu cực sớm (rất mạnh trên Elise đầu/giữa trận, Rell, Alistar, Illaoi).",
        },
        {
            "item_id": "DA_Evenshroud",
            "fallback_name": "Giáp Vai Nguyệt Thần",
            "note": "Trừ Giáp tuyến trước giúp chủ lực vật lý rảnh ô Cung Xanh; hợp Ekko, K'Sante, Garen, Yorick.",
        },
        {
            "item_id": "DA_SteadfastHeart",
            "fallback_name": "Trái Tim Kiên Định",
            "note": "Giảm sát thương ổn định cho Tank phụ khi đã đủ đồ đa dụng và hồi phục.",
        },
        {
            "item_id": "DA_BrambleVest",
            "fallback_name": "Áo Choàng Gai",
            "note": "Ghép theo tình huống khi sảnh có nhiều bài Vô Cực Kiếm, Baron Nashor hoặc sát thương vật lý.",
        },
    ],
    "C": [
        {
            "item_id": "DA_AdaptiveHelm",
            "fallback_name": "Mũ Thích Nghi",
            "note": "Chỉ số lưng chừng; chỉ dùng tình huống cho tướng cần hồi năng lượng thụ động như Sona, Janna, Nunu.",
        },
        {
            "item_id": "DA_NashorsTooth",
            "fallback_name": "Nanh Nashor",
            "note": "Yếu hơn rõ rệt so với Bùa Xanh / Shojin / Chùy Đoản Côn ở Mùa 19; tuyệt đối KHÔNG lắp cho Sona.",
        },
        {
            "item_id": "DA_GiantSlayer",
            "fallback_name": "Diệt Khổng Lồ",
            "note": "Kém ổn định hơn Chùy Đoản Côn và Vô Cực / Găng Bảo Thạch, chỉ cân nhắc khi lobby toàn Tank siêu máu.",
        },
        {
            "item_id": "DA_EdgeOfNight",
            "fallback_name": "Áo Choàng Bóng Tối",
            "note": "Chỉ dùng tình huống cho Sát Thủ/Đấu Sĩ dễ bị dồn chết (Locke, Akali, Pyke, Lee Sin), tránh slam sớm.",
        },
        {
            "item_id": "DA_HextechGunblade",
            "fallback_name": "Kiếm Súng Hextech",
            "note": "Thiếu sát thương so với Găng Bảo Thạch/Chùy Đoản Côn; chỉ dùng tình huống cần hồi máu cho Solo Tank.",
        },
        {
            "item_id": "DA_KrakensFury",
            "fallback_name": "Thịnh Nộ Thủy Quái",
            "note": "Tích sát thương chậm, kém ổn định hơn Cung Xanh / Vô Cực Kiếm / Cuồng Đao trong đa số giao tranh.",
        },
        {
            "item_id": "DA_Quicksilver",
            "fallback_name": "Áo Choàng Thủy Ngân",
            "note": "Bị Quyền Năng Khổng Lồ thay thế vai trò miễn nhiễm khống chế cho Đấu Sĩ; chỉ ghép khi gặp quá nhiều CC cứng.",
        },
        {
            "item_id": "DA_DragonsClaw",
            "fallback_name": "Vuốt Rồng",
            "note": "Thua Giáp Tâm Linh và Vương Miện Hoàng Gia về độ toàn diện; chỉ ghép khi thừa Áo Choàng Bạc gặp sảnh thuần phép.",
        },
    ],
}

ITEM_TIER_MAP: dict[str, str] = {
    entry["item_id"]: tier
    for tier, entries in ITEM_TIER_LIST_RAW.items()
    for entry in entries
}

ITEM_RULES_RAW: list[dict[str, Any]] = [
    {
        "id": "rule_early_utility_slam",
        "title": "Ghép sớm đồ đa dụng để giữ thế Flex",
        "condition": "Ở Stage 2–3 khi chưa chốt khung chủ lực cuối trận",
        "action": "Ưu tiên slam đồ Giảm Hồi Máu (Quỷ Thư Morello, Bùa Đỏ, Áo Choàng Lửa) và Trừ Giáp/Kháng Phép (Cung Xanh, Trượng Hư Vô, Nỏ Sét, Giáp Vai Nguyệt Thần) để giữ máu và xoay bài linh hoạt.",
        "severity": "info",
        "champion_ids": [],
        "item_ids": [
            "DA_Morellonomicon",
            "DA_RedBuff",
            "DA_SunfireCape",
            "DA_LastWhisper",
            "DA_VoidStaff",
            "DA_IonicSpark",
            "DA_Evenshroud",
        ],
        "trait_ids": [],
    },
    {
        "id": "rule_slayer_as_trap",
        "title": "Tránh bẫy ghép sớm đồ Tốc Đánh cho Đồ Tể",
        "condition": "Đang chơi tướng Đồ Tể (Slayer) đầu hoặc giữa trận",
        "action": "Không slam Cuồng Đao Guinsoo hay Bùa Đỏ sớm cho Đồ Tể vì tộc hệ đã tự cộng sẵn Tốc Đánh lớn; hãy ưu tiên Huyết Kiếm, Quyền Năng Khổng Lồ, Móng Vuốt Sterak hoặc Vô Cực Kiếm.",
        "severity": "warning",
        "champion_ids": ["DA_Yasuo19", "DA_Yone19", "DA_Viego19", "DA_Briar19", "DA_Camille19", "DA_Kayn19", "DA_Katarina19"],
        "item_ids": ["DA_GuinsoosRageblade", "DA_RedBuff"],
        "trait_ids": ["DA_Mosher19"],
    },
    {
        "id": "rule_lulu_buff_inherit",
        "title": "Lulu truyền hiệu ứng trang bị qua kỹ năng Buff",
        "condition": "Có Lulu trên sân (đặc biệt bài Hyperpop / Biên Đạo)",
        "action": "Hiệu ứng buff kỹ năng của Lulu kế thừa hiệu ứng trang bị trên người cô — lắp đồ hồi năng lượng (Bùa Xanh / Shojin) + đồ đa dụng (Quỷ Thư Morello, Trượng Hư Vô, Cung Xanh).",
        "severity": "synergy",
        "champion_ids": ["DA_Lulu19"],
        "item_ids": ["DA_BlueBuff", "DA_SpearOfShojin", "DA_Morellonomicon", "DA_VoidStaff", "DA_LastWhisper"],
        "trait_ids": ["DA_GlitterBomb19"],
    },
    {
        "id": "rule_graves_5_pellets",
        "title": "Graves 5 viên đạn kích hoạt mọi hiệu ứng On-Hit",
        "condition": "Chơi Graves hoặc nhặt Tạo Tác / Ấn Tốc Kích",
        "action": "Mỗi phát bắn 5 viên của Graves đều kích hoạt hiệu ứng đòn đánh: tận dụng tối đa Rìu Hỏa Ngục, Rìu Đại Mãng Xà, Đao Tím và Ấn Tốc Kích.",
        "severity": "synergy",
        "champion_ids": ["DA_Graves19"],
        "item_ids": [
            "DA_Artifact_HellfireHatchet",
            "DA_Artifact_TitanicHydra",
            "DA_Artifact_WitsEnd",
            "DA_Swiftstriker19_Emblem",
        ],
        "trait_ids": ["DA_OceanSong19", "DA_Renegade19"],
    },
    {
        "id": "rule_gnar_ap_holder",
        "title": "Gnar giữ đồ SMPT cực khỏe đầu/giữa trận",
        "condition": "Có Gnar 2★ và đang giữ mảnh/đồ SMPT đầu trận",
        "action": "Cho Gnar cầm hộ đồ SMPT ở Stage 2–3 vì SMPT trực tiếp tăng tốc độ cộng dồn Tốc Đánh từ nội tại của Gnar.",
        "severity": "info",
        "champion_ids": ["DA_Gnar19"],
        "item_ids": ["DA_JeweledGauntlet", "DA_Morellonomicon", "DA_RabadonsDeathcap"],
        "trait_ids": ["DA_Pentakill19", "DA_Trickshot19"],
    },
    {
        "id": "rule_sona_no_auto_avoid_shojin_nashor",
        "title": "Sona (7g) không đánh thường — TUYỆT ĐỐI TRÁNH Shojin & Nanh Nashor",
        "condition": "Chơi Sona 7 vàng trên bàn cờ",
        "action": "Sona không đánh thường và tự chuyển toàn bộ SMCK & Tốc Đánh thành SMPT — dùng tốt gần như mọi đồ sát thương (kể cả Vô Cực Kiếm, Kiếm Tử Thần), NHƯNG không bao giờ lắp Ngọn Giáo Shojin hay Nanh Nashor.",
        "severity": "critical",
        "champion_ids": ["DA_Sona19"],
        "item_ids": ["DA_SpearOfShojin", "DA_NashorsTooth", "DA_InfinityEdge", "DA_Deathblade", "DA_BlueBuff"],
        "trait_ids": ["DA_Collab19"],
    },
    {
        "id": "rule_senna_double_mana",
        "title": "Senna 2 đồ hồi năng lượng tung chiêu liên hoàn",
        "condition": "Chơi Senna chủ lực (True Damage Mặt B)",
        "action": "Có thể ghép 2 trang bị hồi năng lượng (Bùa Xanh + Shojin/Mũ Thích Nghi) giúp Senna tung chiêu liên tục gần như không cần đánh thường.",
        "severity": "synergy",
        "champion_ids": ["DA_Senna19"],
        "item_ids": ["DA_BlueBuff", "DA_SpearOfShojin", "DA_AdaptiveHelm"],
        "trait_ids": ["DA_TrueDamage19"],
    },
    {
        "id": "rule_baron_crit_steal",
        "title": "Baron Nashor (7g) đánh cắp chí mạng — ưu tiên đồ Chí Mạng",
        "condition": "Chơi Baron Nashor 7 vàng",
        "action": "Baron đánh cắp tỷ lệ chí mạng của đối thủ, nên ưu tiên ghép Vô Cực Kiếm, Găng Bảo Thạch và lấy Lõi Khảm Bảo Thạch để tối đa sát thương.",
        "severity": "synergy",
        "champion_ids": ["DA_BaronNashor19"],
        "item_ids": ["DA_InfinityEdge", "DA_JeweledGauntlet"],
        "trait_ids": ["DA_BaronNashor19_UniqueTrait"],
    },
    {
        "id": "rule_blue_buff_exceptions",
        "title": "Ngoại lệ Bùa Xanh: Zeri và Beach Pop",
        "condition": "Định ghép Bùa Xanh cho Zeri hoặc đội hình Beach Pop",
        "action": "Bùa Xanh mạnh cho đa số chủ lực tung chiêu, nhưng Zeri và Beach Pop đã có sẵn cơ chế cộng Tốc Đánh / Năng lượng nội tại — ưu tiên đồ sát thương hoặc Shojin thay thế.",
        "severity": "warning",
        "champion_ids": ["DA_Zeri19", "DA_Taliyah19", "DA_Syndra19", "DA_Zoe19"],
        "item_ids": ["DA_BlueBuff"],
        "trait_ids": ["DA_OceanSong19"],
    },
    {
        "id": "rule_anti_heal_mandatory",
        "title": "Meta Tank hồi máu/lá chắn bắt buộc có Giảm Hồi Máu",
        "condition": "Đã ghép từ 3 trang bị trở lên ở giữa/cuối trận",
        "action": "Vương Miện Hoàng Gia (+25% hồi máu/lá chắn) và Giáp Tâm Linh khiến tuyến trước hồi phục rất mạnh — luôn có ít nhất 1 món Giảm Hồi Máu (Quỷ Thư Morello, Bùa Đỏ hoặc Áo Choàng Lửa).",
        "severity": "warning",
        "champion_ids": [],
        "item_ids": ["DA_Morellonomicon", "DA_RedBuff", "DA_SunfireCape"],
        "trait_ids": [],
    },
]

CHAMPION_ITEM_SYNERGIES_RAW: list[dict[str, Any]] = [
    {
        "champion_id": "DA_Lulu19",
        "mechanic": "Hiệu ứng buff từ kỹ năng Lulu kế thừa toàn bộ hiệu ứng trang bị trên người cô — biến Lulu thành máy rải debuff toàn bản đồ.",
        "recommended_item_ids": ["DA_BlueBuff", "DA_SpearOfShojin", "DA_Morellonomicon", "DA_VoidStaff", "DA_LastWhisper"],
        "avoid_item_ids": [],
    },
    {
        "champion_id": "DA_Graves19",
        "mechanic": "5 viên đạn mỗi phát bắn đều kích hoạt hiệu ứng đòn đánh (on-hit) — cộng hưởng đột biến với Rìu Hỏa Ngục, Rìu Đại Mãng Xà, Đao Tím và Ấn Tốc Kích.",
        "recommended_item_ids": [
            "DA_Artifact_HellfireHatchet",
            "DA_Artifact_TitanicHydra",
            "DA_Artifact_WitsEnd",
            "DA_Swiftstriker19_Emblem",
        ],
        "avoid_item_ids": [],
    },
    {
        "champion_id": "DA_Gnar19",
        "mechanic": "SMPT trực tiếp tăng tốc độ tích Tốc Đánh nội tại, giúp Gnar giữ đồ phép cực khỏe đầu–giữa trận và in vàng cùng Kiếm Của Tay Bạc.",
        "recommended_item_ids": ["DA_JeweledGauntlet", "DA_Morellonomicon", "DA_RabadonsDeathcap", "DA_Artifact_GamblersBlade"],
        "avoid_item_ids": [],
    },
    {
        "champion_id": "DA_Sona19",
        "mechanic": "Sona (7g) KHÔNG đánh thường và tự chuyển toàn bộ SMCK & Tốc Đánh thành SMPT — dùng tốt cả Vô Cực Kiếm và Kiếm Tử Thần, nhưng TUYỆT ĐỐI tránh Shojin và Nanh Nashor.",
        "recommended_item_ids": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_InfinityEdge", "DA_Deathblade", "DA_RabadonsDeathcap"],
        "avoid_item_ids": ["DA_SpearOfShojin", "DA_NashorsTooth"],
    },
    {
        "champion_id": "DA_Senna19",
        "mechanic": "Có thể trang bị 2 món hồi năng lượng để tung chiêu liên hoàn mà hầu như không cần đánh thường.",
        "recommended_item_ids": ["DA_BlueBuff", "DA_SpearOfShojin", "DA_AdaptiveHelm", "DA_InfinityEdge"],
        "avoid_item_ids": [],
    },
    {
        "champion_id": "DA_BaronNashor19",
        "mechanic": "Baron Nashor (7g) đánh cắp tỷ lệ chí mạng của kẻ địch — tối đa sức mạnh với Vô Cực Kiếm, Găng Bảo Thạch và Lõi Khảm Bảo Thạch.",
        "recommended_item_ids": ["DA_InfinityEdge", "DA_JeweledGauntlet", "DA_Bloodthirster", "DA_LastWhisper"],
        "avoid_item_ids": [],
    },
    {
        "champion_id": "DA_Jax19",
        "mechanic": "Hấp thụ cực tốt gần như mọi Tạo Tác (Đại Bác Liên Thanh, Kiếm Tai Ương, Lõi Bình Minh, Đao Tím, Giáp Tay Seeker) và cặp Cuồng Đao + Shojin cùng Lõi hồi năng lượng/SMPT.",
        "recommended_item_ids": [
            "DA_Bloodthirster",
            "DA_TitansResolve",
            "DA_Artifact_RapidFireCannon",
            "DA_Artifact_LichBane",
            "DA_Artifact_Dawncore",
            "DA_Artifact_WitsEnd",
            "DA_Artifact_SeekersArmguard",
        ],
        "avoid_item_ids": [],
    },
    {
        "champion_id": "DA_Karthus19",
        "mechanic": "Cần tối đa chỉ số SMPT bùng nổ để quét sạch mục tiêu trong 1–2 lần tung chiêu, ưu tiên sát thương thuần hơn là hồi năng lượng.",
        "recommended_item_ids": ["DA_JeweledGauntlet", "DA_RabadonsDeathcap", "DA_StrikersFlail"],
        "avoid_item_ids": ["DA_SpearOfShojin", "DA_BlueBuff"],
    },
    {
        "champion_id": "DA_Qiyana19",
        "mechanic": "Kiếm Tử Thần mạnh hơn Vô Cực Kiếm trên Qiyana; ở đầu trận lắp hồi năng lượng + sinh tồn để đánh chuỗi thua farm vàng cực hiệu quả.",
        "recommended_item_ids": ["DA_Deathblade", "DA_Bloodthirster", "DA_EdgeOfNight"],
        "avoid_item_ids": ["DA_InfinityEdge"],
    },
]

# =============================================================================
# SECTION 2: ECONOMY, TEMPO, UNLOCK, AUGMENTS & ARTIFACTS
# =============================================================================

UNLOCK_RULES_RAW: list[dict[str, Any]] = [
    {
        "id": "unlock_avoid_early_traitbot",
        "champion_id": "",
        "fallback_name": "Nguyên tắc Mở Khóa",
        "title": "Không mở khóa sớm tướng kích hệ nếu chưa đưa vào sân ngay",
        "tip": "Mở khóa sớm các tướng kích hệ mà chưa sử dụng ngay sẽ làm loãng bể tướng cửa hàng và thất thoát lợi tức vàng ở Stage 2–3.",
        "related_champion_ids": [],
        "related_trait_ids": [],
    },
    {
        "id": "unlock_samira_bridge",
        "champion_id": "DA_Samira19",
        "fallback_name": "Samira",
        "title": "Samira (2g, 3 tộc hệ) làm cầu nối mở khóa siêu tốc Evelynn & Vayne",
        "tip": "Samira sở hữu cùng lúc 3 tộc hệ (Cổ Điển, Ngoại Đạo, Xạ Thuật Sư) — kẹp sớm Samira giúp hoàn thành điều kiện mở khóa Evelynn và Vayne nhanh hơn nhiều.",
        "related_champion_ids": ["DA_Evelynn19", "DA_Vayne19"],
        "related_trait_ids": ["DA_Virtuosos19", "DA_Renegade19", "DA_Trickshot19"],
    },
    {
        "id": "unlock_ashe_pve",
        "champion_id": "DA_Ashe19",
        "fallback_name": "Ashe",
        "title": "Ashe mở khóa ngay từ vòng quái PvE — giữ đồ AD/AS đầu–giữa trận",
        "tip": "Tận dụng các vòng quái đầu trận để mở khóa sớm Ashe: đây là một trong những tướng cầm hộ đồ SMCK và Tốc Đánh mạnh nhất ở Stage 2–3.",
        "related_champion_ids": [],
        "related_trait_ids": ["DA_OceanSong19", "DA_Swiftstriker19"],
    },
    {
        "id": "unlock_alistar_chainvest",
        "champion_id": "DA_Alistar19",
        "fallback_name": "Alistar",
        "title": "Alistar mở khóa bằng BẤT KỲ đồ Giáp Lưới nào (trừ Gnar & Jhin)",
        "tip": "Lắp bất kỳ trang bị nào có mảnh Giáp Lưới (kể cả Ấn Tộc/Hệ ghép từ Giáp Lưới) lên Pháp Sư hoặc Xạ Thủ để mở khóa Alistar — ngoại trừ Gnar và Jhin.",
        "related_champion_ids": ["DA_Gnar19", "DA_Jhin19"],
        "related_trait_ids": ["DA_Alistar19_UniqueTrait", "DA_Arcanist19"],
    },
    {
        "id": "unlock_taliyah_pyke_vladimir",
        "champion_id": "DA_Taliyah19",
        "fallback_name": "Taliyah",
        "title": "Thiếu tướng 5 vàng mở khóa Taliyah → chủ động mở Pyke hoặc Vladimir trước",
        "tip": "Khi cần hoàn thành điều kiện tướng 5 vàng cho Taliyah, hãy chủ động mở khóa Pyke hoặc Vladimir trước vì cả hai không đòi hỏi ép khung đội hình cứng.",
        "related_champion_ids": ["DA_Pyke19", "DA_Vladimir19"],
        "related_trait_ids": ["DA_OceanSong19"],
    },
    {
        "id": "unlock_smeech_traits",
        "champion_id": "DA_Smeech19",
        "fallback_name": "Smeech",
        "title": "Tận dụng Collab / Heartsteel / Illbeats để mở khóa Smeech dễ dàng",
        "tip": "Kẹp các tộc hệ Collab, Heartsteel hoặc Illbeats giúp kích đủ điều kiện mở khóa Smeech (7 vàng) mượt hơn rất nhiều ở giai đoạn giữa–cuối trận.",
        "related_champion_ids": ["DA_Sona19"],
        "related_trait_ids": ["DA_Collab19", "DA_Heartsteel19", "DA_Illbeats19", "DA_Jazz19"],
    },
]

TEMPO_HACKS_RAW: list[dict[str, Any]] = [
    {
        "id": "tempo_fast_lv7",
        "title": "Fast Lv.7 ở 3-3 hoặc 3-5 để mở khóa & bắt sớm tướng 4 vàng",
        "stage": "3-3 / 3-5",
        "tip": "Khi đang giữ chuỗi thắng dài hoặc chuỗi thua 8-Bit cực giàu vàng, lên thẳng cấp 7 ở 3-3 hoặc 3-5 để mở khóa và roll sớm các chủ lực/tank 4 vàng mạnh áp đảo lobby.",
        "champion_ids": ["DA_MissFortune19"],
        "trait_ids": ["DA_MissFortune19_UniqueTrait"],
    },
    {
        "id": "tempo_qiyana_losestreak",
        "title": "Qiyana chuỗi thua farm vàng với đồ Hồi Năng Lượng + Sinh Tồn",
        "stage": "Stage 2–3",
        "tip": "Khi đánh chuỗi thua có Qiyana sớm, lắp đồ hồi năng lượng và sinh tồn cho Qiyana để kéo dài thời gian sống, tạo nguồn vàng ổn định trước khi xoay bài.",
        "champion_ids": ["DA_Qiyana19"],
        "trait_ids": ["DA_TrueDamage19", "DA_Renegade19"],
    },
    {
        "id": "tempo_kennen_pve_solo",
        "title": "Kennen 1 vàng solo trọn 3 vòng quái PvE KHÔNG cần trang bị",
        "stage": "Stage 1 (PvE)",
        "tip": "Kennen 1 vàng một mình dọn sạch cả 3 vòng quái đầu trận mà không cần lắp đồ — giúp bạn bán hết hàng chờ tối ưu mốc lợi tức 10 vàng cực sớm.",
        "champion_ids": ["DA_Kennen19"],
        "trait_ids": ["DA_TrueDamage19", "DA_Bodyguard19"],
    },
    {
        "id": "tempo_seraphine_bank_hack",
        "title": "Hack ngân hàng Seraphine từ vòng 3-2 (lên 3★ sớm & farm Duplicator)",
        "stage": "3-2 → Stage 4",
        "tip": "Từ 3-2, Seraphine có tỷ lệ rất cao tặng đúng tướng bạn vừa ra sân ở vòng trước: roll tích 5–6 bản sao một tướng 1 vàng ở Stage 3; đạt 7–8 bản sao thì roll xuống 30–40 vàng để lên 3★ sớm lấy mốc nâng cấp kỹ năng (1 và 4 tướng 3★). Tướng 3★ để trên hàng chờ vẫn tiếp tục sinh Máy Sao Chép Tướng!",
        "champion_ids": ["DA_Seraphine19_Indie"],
        "trait_ids": ["DA_Seraphine19_IndieTrait"],
    },
    {
        "id": "tempo_tf_bench_gift",
        "title": "Hack quà hàng chờ Twisted Fate (4-of-a-kind / 5-of-a-kind)",
        "stage": "Stage 4–5",
        "tip": "Giữ Twisted Fate trên hàng chờ và chỉ kéo vào sân khi cửa hàng xuất hiện 4 lá giống nhau hoặc 5 lá giống nhau (cực giá trị khi còn mảnh trang bị lẻ) hoặc khi cần Giảm Hồi Máu khẩn cấp; kết hợp cực mạnh với Lõi reroll để spam quà.",
        "champion_ids": ["DA_TwistedFate19"],
        "trait_ids": ["DA_TwistedFate19_UniqueTrait"],
    },
    {
        "id": "tempo_bonus_gift_synergy",
        "title": "Lõi Quà Tặng Thêm (Bonus Gift) cộng hưởng 7 cơ chế thưởng",
        "stage": "2-1 / 3-2 / 4-2",
        "tip": "Lõi Quà Tặng Thêm / Quà Tặng Thêm+ áp dụng trực tiếp cho Hyperpop, Ionic Spark, 8-Bit, Twisted Fate, Ấn Smeech, Seraphine và Collab — giá trị kinh tế tăng đột biến.",
        "champion_ids": ["DA_TwistedFate19", "DA_Seraphine19_Indie", "DA_Smeech19"],
        "trait_ids": ["DA_GlitterBomb19", "DA_IonicSpark19", "DA_MissFortune19_UniqueTrait", "DA_Collab19"],
        "augment_ids": ["DA_BonusGift", "DA_BonusGiftPlus"],
    },
]

AUGMENT_ARTIFACT_SYNERGIES_RAW: list[dict[str, Any]] = [
    {
        "id": "aug_glass_cannon_yone",
        "kind": "augment",
        "title": "Lấy Công Bù Thủ + Heartsteel Yone",
        "tip": "Combo cực lỗi: Lấy Công Bù Thủ khuếch đại mạnh lượng sát thương dồn và hút máu của Yone trong đội hình Heartsteel.",
        "augment_ids": ["DA_GlassCannon_Silver", "DA_GlassCannon_Gold"],
        "item_ids": ["DA_Bloodthirster", "DA_TitansResolve"],
        "champion_ids": ["DA_Yone19"],
        "trait_ids": ["DA_Heartsteel19"],
    },
    {
        "id": "aug_frontline_dash_vayne_lucian",
        "kind": "augment",
        "title": "Giữ Vững Hàng Ngũ / Tập Chịu Đòn / Ôm Tập Thể + Vayne & Lucian hàng đầu",
        "tip": "Đặt Vayne hoặc Lucian ở hàng đầu để nhận trọn chỉ số cộng thêm từ Giữ Vững Hàng Ngũ / Tập Chịu Đòn / Ôm Tập Thể vì cả hai sẽ lập tức lướt lùi về tuyến sau an toàn.",
        "augment_ids": ["DA_HoldTheLine", "DA_BoxingLessons", "DA_GroupHugI", "DA_GroupHugII"],
        "item_ids": [],
        "champion_ids": ["DA_Vayne19", "DA_Lucian19"],
        "trait_ids": [],
    },
    {
        "id": "aug_solo_leveling_early",
        "kind": "augment",
        "title": "Tôi Thăng Cấp Một Mình trên Katarina / Kennen 2★ / Qiyana",
        "tip": "Chọn Katarina, Kennen 2★ hoặc Qiyana để gánh một mình đầu trận khi lấy Lõi Tôi Thăng Cấp Một Mình — thắng dễ chuỗi đầu và tích kinh tế vượt trội.",
        "augment_ids": ["DA_SoloLeveling"],
        "item_ids": [],
        "champion_ids": ["DA_Katarina19", "DA_Kennen19", "DA_Qiyana19"],
        "trait_ids": [],
    },
    {
        "id": "aug_cry_woven_jax_kaisa",
        "kind": "augment",
        "title": "Giọt Lệ Bi Ai / Ma Thuật Đan Kết + Jax & Kai'Sa (Cuồng Đao + Shojin)",
        "tip": "Lắp bộ đôi Cuồng Đao Guinsoo + Ngọn Giáo Shojin cho Jax hoặc Kai'Sa khi có Giọt Lệ Bi Ai hoặc Ma Thuật Đan Kết để cộng dồn năng lượng/SMPT không giới hạn.",
        "augment_ids": ["DA_CryMeARiver", "DA_WovenMagic"],
        "item_ids": ["DA_GuinsoosRageblade", "DA_SpearOfShojin"],
        "champion_ids": ["DA_Jax19", "DA_Kaisa19"],
        "trait_ids": [],
    },
    {
        "id": "aug_destiny_blindbox_econ",
        "kind": "augment",
        "title": "Vận Mệnh / Hộp Mù chỉ chọn khi chưa chốt bài & kinh tế khỏe",
        "tip": "Chỉ nên lấy các Lõi Vận Mệnh (Bạc/Vàng/Kim Cương) hoặc Hộp Mù khi bạn chưa khóa chặt vào một khung đội hình cố định và lượng vàng đang ổn định.",
        "augment_ids": ["DA_SilverDestiny", "DA_GoldDestiny", "DA_PrismaticDestiny", "DA_VIPAccess", "DA_VIPAccessII"],
        "item_ids": [],
        "champion_ids": [],
        "trait_ids": [],
    },
    {
        "id": "aug_reforger_pandora_smeech",
        "kind": "augment",
        "title": "Búa Rèn / Trang Bị Pandora cuối trận để xoay Ấn cho Smeech",
        "tip": "Giữ Búa Rèn hoặc tận dụng Trang Bị Pandora ở cuối trận để xoay Ấn Tộc/Hệ phù hợp kích sức mạnh tối đa cho Smeech (7 vàng).",
        "augment_ids": ["DA_PandorasItemsI", "DA_PandorasItemsIIMinus", "DA_PandorasItemsIIPlus", "DA_PandorasItemsIII"],
        "item_ids": ["DA_Reforger"],
        "champion_ids": ["DA_Smeech19"],
        "trait_ids": ["DA_Jazz19", "DA_Mosher19"],
    },
    {
        "id": "art_gamblers_blade_gold",
        "kind": "artifact",
        "title": "Kiếm Của Tay Bạc biến Gnar & Kai'Sa thành máy in vàng",
        "tip": "Với tốc đánh cộng dồn cực nhanh, Gnar và Kai'Sa cầm Kiếm Của Tay Bạc tạo lượng vàng khổng lồ giúp lên cấp 8–9 trước toàn lobby.",
        "augment_ids": [],
        "item_ids": ["DA_Artifact_GamblersBlade"],
        "champion_ids": ["DA_Gnar19", "DA_Kaisa19"],
        "trait_ids": [],
    },
    {
        "id": "art_jax_universal_holder",
        "kind": "artifact",
        "title": "Jax sử dụng hoàn hảo gần như mọi Tạo Tác",
        "tip": "Jax tận dụng cực mạnh Đại Bác Liên Thanh, Kiếm Tai Ương, Lõi Bình Minh, Đao Tím và Giáp Tay Seeker — nhặt sớm các Tạo Tác này là tín hiệu chốt Vệ Sĩ Reroll.",
        "augment_ids": [],
        "item_ids": [
            "DA_Artifact_RapidFireCannon",
            "DA_Artifact_LichBane",
            "DA_Artifact_Dawncore",
            "DA_Artifact_WitsEnd",
            "DA_Artifact_SeekersArmguard",
        ],
        "champion_ids": ["DA_Jax19"],
        "trait_ids": ["DA_Bodyguard19"],
    },
    {
        "id": "aug_bard_odd_xp_fix",
        "kind": "augment",
        "title": "Bard xử lý XP lẻ từ Quá Tải Tư Duy / Thông Thoáng / Kiên Nhẫn Học Tập",
        "tip": "Kẹp Bard để làm tròn lượng XP lẻ phát sinh từ Quá Tải Tư Duy, Thông Thoáng hoặc Kiên Nhẫn Học Tập (chú ý giữ nhịp chuỗi thắng/thua).",
        "augment_ids": ["DA_CognitiveOverload", "DA_ClearMind", "DA_PatientStudy"],
        "item_ids": [],
        "champion_ids": ["DA_Bard19"],
        "trait_ids": ["DA_Jazz19"],
    },
    {
        "id": "aug_cheat_code_multi_line",
        "kind": "augment",
        "title": "Mã Gian Lận: đọc cùng lúc 3–4 dòng nhiệm vụ",
        "tip": "Khi chọn Mã Gian Lận, hãy đọc trước đồng thời 3–4 dòng nhiệm vụ để sắp xếp đội hình và trang bị hoàn thành song song nhiều mục tiêu trong cùng một vòng.",
        "augment_ids": ["DA_CheatCode", "DA_CheatCodeGold", "DA_CheatCodePrismatic"],
        "item_ids": [],
        "champion_ids": [],
        "trait_ids": [],
    },
    {
        "id": "aug_jeweled_lotus_baron",
        "kind": "augment",
        "title": "Khảm Bảo Thạch + Baron Nashor đánh cắp chí mạng",
        "tip": "Khảm Bảo Thạch cộng hưởng trực tiếp với nội tại đánh cắp tỷ lệ chí mạng của Baron Nashor (7g), giúp Baron bùng nổ sát thương diện rộng cuối trận.",
        "augment_ids": ["DA_JeweledLotus_I", "DA_JeweledLotus_II"],
        "item_ids": ["DA_InfinityEdge", "DA_JeweledGauntlet"],
        "champion_ids": ["DA_BaronNashor19"],
        "trait_ids": [],
    },
]

# =============================================================================
# SECTION 3: 14 TEAM COMPS & TOP 5 FLEX TANKS (+ 2 TRAPS)
# =============================================================================

COMP_ARCHETYPES_RAW: list[dict[str, Any]] = [
    {
        "id": "arch_exodia_fast9",
        "name": "Exodia / Fast 9",
        "keywords": ["exodia", "fast 9", "zeri", "smeech", "sona", "goth", "max cap"],
        "key_champion_ids": ["DA_Zeri19", "DA_Smeech19", "DA_Rell19", "DA_DrMundo19", "DA_Pyke19"],
        "key_trait_ids": ["DA_Zeri19_UniqueTrait", "DA_Jazz19", "DA_RnB19", "DA_Manager19"],
        "carries_and_tanks": "Chủ lực: Zeri, Smeech, Pyke · Tank chính: Rell, Dr. Mundo (tích máu trước ở giữa hàng 1).",
        "strategy": "Giữ máu chuỗi thắng dài hoặc kinh tế siêu giàu (8-Bit / Lõi kinh tế / Kiếm Của Tay Bạc) để lên thẳng Lv.9 xoay sang khung tướng 5–7 vàng giá trị tối đa.",
        "win_condition": "Đạt Lv.9 với Rell + Dr. Mundo 2★ che chắn cho Zeri & Smeech 2★ (có Ấn xoay từ Búa Rèn/Pandora cho Smeech).",
    },
    {
        "id": "arch_5_prodigy",
        "name": "5 Phi Thường (Prodigy)",
        "keywords": ["phi thuong", "prodigy", "malzahar", "alune", "composer", "ekko"],
        "key_champion_ids": ["DA_Ekko19", "DA_Malzahar19", "DA_Alune19", "DA_Janna19", "DA_Lux19", "DA_Neeko19"],
        "key_trait_ids": ["DA_Prodigy19"],
        "carries_and_tanks": "Solo Tank: Ekko (Vương Miện Hoàng Gia + Giáp Tâm Linh + Thú Tượng) · Chủ lực phép: Malzahar & Alune.",
        "strategy": "Kích mốc 5 Phi Thường (hoặc có Ấn Phi Thường), để Ekko Solo Tank hút toàn bộ sát thương giúp hàng sau xả chiêu liên tục. Xếp Malzahar cạnh Alune để đồng bộ trừ Kháng Phép.",
        "win_condition": "Ekko 3★ hoặc 2★ full 3 đồ hồi phục/khiên đứng vững tuyến đầu trong khi Malzahar & Alune có Quỷ Thư + Bùa Xanh quét bàn.",
    },
    {
        "id": "arch_hyperpop",
        "name": "Hyperpop (Ziggs → Teemo)",
        "keywords": ["hyperpop", "ziggs", "teemo", "lulu", "kobuko"],
        "key_champion_ids": ["DA_Ziggs19", "DA_Teemo19", "DA_Lulu19", "DA_Tristana19", "DA_Kobuko19"],
        "key_trait_ids": ["DA_GlitterBomb19"],
        "carries_and_tanks": "Giữ đồ: Ziggs → Chuyển sang Teemo cuối trận · Hỗ trợ đa dụng: Lulu (Quỷ Thư/Trượng Hư Vô) · Tank: Kobuko + Tank Flex.",
        "strategy": "Dùng Ziggs cầm đồ phép giữ chuỗi đầu–giữa trận kết hợp Lulu buff kế thừa hiệu ứng trang bị. Rất mạnh khi có Lõi Quà Tặng Thêm (Bonus Gift).",
        "win_condition": "Mở khóa và lên Teemo 2★ cuối trận cầm bộ 3 đồ phép chuẩn cùng Lulu buff tốc độ tung chiêu.",
    },
    {
        "id": "arch_seraphine_reroll",
        "name": "Seraphine Reroll (1g / 4 Tướng 3★)",
        "keywords": ["seraphine", "indie", "reroll 1", "bank"],
        "key_champion_ids": ["DA_Seraphine19_Indie", "DA_Kennen19", "DA_Lillia19", "DA_Neeko19", "DA_Ziggs19"],
        "key_trait_ids": ["DA_Seraphine19_IndieTrait"],
        "carries_and_tanks": "Trung tâm: Seraphine (hack ngân hàng từ 3-2) · Các tướng 1 vàng 3★ (Kennen, Lillia, Neeko, Ziggs/Zoe).",
        "strategy": "Khai thác hack ngân hàng Seraphine từ 3-2: roll sẵn 5–6 bản sao tướng 1 vàng ở Stage 3, chạm 7–8 bản sao thì xả xuống 30–40g lên 3★ sớm kích mốc 1 và 4 tướng 3★ (tướng 3★ trên hàng chờ vẫn sinh Duplicator).",
        "win_condition": "Chạm mốc 4 tướng 3★ sớm để nâng cấp tối đa kỹ năng Seraphine và dùng Máy Sao Chép hoàn thiện chủ lực 4–5 vàng.",
    },
    {
        "id": "arch_3_rock_flex",
        "name": "3 Rock Flex",
        "keywords": ["rock", "locke", "vayne", "pyke", "swain"],
        "key_champion_ids": ["DA_Locke19", "DA_Vayne19", "DA_Pyke19", "DA_Swain19", "DA_Camille19"],
        "key_trait_ids": ["DA_DemonVision19"],
        "carries_and_tanks": "Chủ lực linh hoạt: Locke (A3/A5 tỉa góc), Vayne, Pyke · Tank: Swain + Top 5 Tank Flex (Amumu/Alistar/Garen).",
        "strategy": "Xoay bài linh hoạt quanh bộ khung 3 Rock ở Lv.8, tận dụng Samira mở khóa nhanh Vayne và chủ động mở Pyke. Canh góc Locke A3/A5 bắt thẳng chủ lực đứng Ô Quản Lý.",
        "win_condition": "Locke 2★ + Pyke 2★ càn tuyến sau trong khi Vayne/Tank Flex giữ nhịp sát thương ổn định.",
    },
    {
        "id": "arch_ionic_spark",
        "name": "Ionic Spark (7 → 5/3)",
        "keywords": ["ionic spark", "no set", "annie", "tibbers", "jinx", "aurora", "gwen", "yunara"],
        "key_champion_ids": ["DA_Annie19", "DA_Tibbers19", "DA_Jinx19", "DA_Aurora19", "DA_Gwen19", "DA_Shyvana19"],
        "key_trait_ids": ["DA_IonicSpark19"],
        "carries_and_tanks": "Chủ lực: Jinx / Aurora / Gwen · Tank: Tibbers + Annie (chếch trước Tank chính) + Tank cứng kẹp cùng (tránh để Shyvana Solo Tank).",
        "strategy": "Đánh 7 Ionic Spark đầu–giữa trận tích tài nguyên (cộng hưởng Quà Tặng Thêm), sau đó về cuối trận giảm xuống mốc 5 hoặc 3 Ionic Spark để kẹp thêm tướng 5 vàng chất lượng.",
        "win_condition": "Chuyển đổi mượt từ 7 Ionic Spark sang 5/3 Ionic Spark + Gwen 2★ và dàn Tank 5 vàng ở Lv.9.",
    },
    {
        "id": "arch_kda_reroll",
        "name": "K/DA Reroll",
        "keywords": ["k/da", "kda", "evelynn", "ahri", "akali k/da", "akali kda"],
        "key_champion_ids": ["DA_Evelynn19", "DA_19_Ahri", "DA_AkaliKDA19", "DA_Leona19", "DA_Lillia19", "DA_Gragas19"],
        "key_trait_ids": ["DA_KDA19"],
        "carries_and_tanks": "Chủ lực: Evelynn 3★ / Ahri / Akali (K/DA) · Tank: Leona, Gragas, Lillia.",
        "strategy": "Dùng Samira (2g) làm cầu nối mở khóa Evelynn cực nhanh; tận dụng ô K/DA tăng máu & sát thương, xếp Evelynn ở góc có thể body-block cận chiến địch.",
        "win_condition": "Evelynn 3★ hoặc Ahri 2★ + Akali (K/DA) 2★ trên ô K/DA với Leona 2★ giữ vững tuyến trước.",
    },
    {
        "id": "arch_true_damage_b",
        "name": "True Damage Mặt B",
        "keywords": ["true damage", "senna", "yasuo", "akali true damage", "qiyana", "freestyle"],
        "key_champion_ids": ["DA_Akali_TrueDamage19", "DA_Senna19", "DA_Yasuo19", "DA_Ekko19", "DA_Qiyana19"],
        "key_trait_ids": ["DA_TrueDamage19", "DA_Akali_TrueDamage19_UniqueTrait"],
        "carries_and_tanks": "Chủ lực: Akali (True Damage), Senna (2 món hồi năng lượng), Yasuo · Tank: Ekko.",
        "strategy": "Dùng Qiyana chuỗi thua farm vàng đầu trận nếu mở yếu, hoặc giữ máu với Kennen/Senna. Lắp 2 món hồi năng lượng cho Senna xả chiêu liên tục và tránh bẫy đồ tốc đánh sớm trên Yasuo (Đồ Tể).",
        "win_condition": "Mở khóa Akali (True Damage) 2★ kết hợp Senna 3★ / Yasuo 2★ đủ Huyết Kiếm + Quyền Năng Khổng Lồ.",
    },
    {
        "id": "arch_virtuosos",
        "name": "Cổ Điển (Classical)",
        "keywords": ["co dien", "classical", "virtuoso", "jhin", "thresh", "vladimir"],
        "key_champion_ids": ["DA_Jhin19", "DA_Thresh19", "DA_Vladimir19", "DA_Samira19", "DA_RenataGlasc19", "DA_Nasus19"],
        "key_trait_ids": ["DA_Virtuosos19"],
        "carries_and_tanks": "Chủ lực: Jhin (Vô Cực + Cung Xanh) & Vladimir · Tank chính: Thresh (Vương Miện Hoàng Gia + Giáp Tâm Linh).",
        "strategy": "Giữ máu bằng Samira / Nasus / Renata đầu trận, lên Lv.8 ổn định Thresh + Jhin 2★ rồi mở khóa Vladimir 5 vàng nâng ngưỡng sát thương phép và chống chịu.",
        "win_condition": "Thresh 2★ siêu trâu che chắn cho Jhin 2★ bắn tỉa và Vladimir 2★ càn giao tranh dài hơi.",
    },
    {
        "id": "arch_bodyguard_reroll",
        "name": "Vệ Sĩ Reroll (Renata Glasc / Jax)",
        "keywords": ["ve si", "bodyguard", "renata", "jax", "kennen"],
        "key_champion_ids": ["DA_RenataGlasc19", "DA_Jax19", "DA_KSante19", "DA_Nasus19", "DA_Leona19", "DA_Kennen19"],
        "key_trait_ids": ["DA_Bodyguard19"],
        "carries_and_tanks": "Chủ lực: Renata Glasc 3★ & Jax 3★ (dùng tốt hầu hết Tạo Tác) · Tank: K'Sante (đối diện Solo Tank địch), Nasus, Leona.",
        "strategy": "Slow roll ở Lv.6 tìm Renata Glasc 3★ và Jax 3★ trong khung 4–6 Vệ Sĩ. Nếu có Lõi Giọt Lệ Bi Ai / Ma Thuật Đan Kết hoặc Tạo Tác cho Jax thì sức mạnh tăng đột biến.",
        "win_condition": "Jax 3★ (Huyết Kiếm + Quyền Năng / Tạo Tác) + Renata Glasc 3★ (Bùa Xanh + Quỷ Thư) áp đảo từ Stage 4.",
    },
    {
        "id": "arch_illbeats",
        "name": "Illbeats",
        "keywords": ["illbeats", "draven", "illaoi", "yuumi", "braum"],
        "key_champion_ids": ["DA_Draven19", "DA_Illaoi19", "DA_Yuumi19", "DA_Braum19"],
        "key_trait_ids": ["DA_Illbeats19"],
        "carries_and_tanks": "Chủ lực: Draven (Vô Cực + Bùa Xanh/Shojin + Cung Xanh) & Yuumi (Quỷ Thư + Trượng Hư Vô) · Tank: Illaoi & Braum.",
        "strategy": "Roll ở Lv.7 hoàn thiện Draven 3★ + Braum 3★ hoặc lên Lv.8 kẹp Yuumi + Xạ Thuật Sư. Xếp Draven cùng cánh chủ lực địch để rìu/đạn nảy thẳng vào góc và Yuumi cạnh nguồn sát thương phép.",
        "win_condition": "Draven 3★ đủ đồ kết hợp Illaoi/Braum cực lì đòn câu giờ cho Yuumi đốt và trừ Kháng Phép toàn đội hình địch.",
    },
    {
        "id": "arch_pentakill_viego",
        "name": "Pentakill / Viego Snowball",
        "keywords": ["pentakill", "viego", "diego", "karthus", "kayle", "yorick", "mordekaiser"],
        "key_champion_ids": ["DA_Viego19", "DA_Karthus19", "DA_Kayle19", "DA_Yorick19", "DA_Mordekaiser19"],
        "key_trait_ids": ["DA_Pentakill19", "DA_Mosher19"],
        "carries_and_tanks": "Chủ lực: Viego (Huyết Kiếm + Quyền Năng + Sterak), Karthus (thuần SMPT, tránh Shojin/Bùa Xanh), Kayle · Tank: Yorick (xếp cùng cánh Đấu Sĩ địch).",
        "strategy": "Tận dụng chuỗi thắng sớm Pentakill để lăn cầu tuyết, tuyệt đối không slam Cuồng Đao/Bùa Đỏ cho Viego (Đồ Tể đã cộng tốc đánh). Bổ sung Mordekaiser 5 vàng để cap cuối trận.",
        "win_condition": "Viego 3★ hoặc Kayle + Mordekaiser 2★ lăn cầu tuyết hạ gục nhanh tuyến trước nhờ Yorick giảm tốc đánh và Karthus dứt điểm.",
    },
    {
        "id": "arch_trickshot",
        "name": "Xạ Thuật Sư (Trickshot)",
        "keywords": ["xa thuat su", "trickshot", "samira", "kai'sa", "kaisa"],
        "key_champion_ids": ["DA_Samira19", "DA_Kaisa19", "DA_Draven19", "DA_Vayne19", "DA_Xayah19"],
        "key_trait_ids": ["DA_Trickshot19"],
        "carries_and_tanks": "Chủ lực: Samira, Kai'Sa (in vàng với Kiếm Của Tay Bạc), Draven/Vayne/Xayah · Tank: Top 5 Tank Flex (K'Sante, Amumu, Alistar).",
        "strategy": "Xếp chủ lực Xạ Thuật Sư cùng cánh chủ lực đối thủ để đạn nảy lan trúng tuyến sau. Kai'Sa tận dụng tốt cả Cuồng Đao + Cung Xanh lẫn combo Cuồng Đao + Shojin khi có Lõi phù hợp.",
        "win_condition": "Kích 4 Xạ Thuật Sư với 2 chủ lực tuyến sau đủ Cung Xanh + Vô Cực và hàng Tank Flex cứng.",
    },
    {
        "id": "arch_heavenscale",
        "name": "Cổ Phong (Gu Feng)",
        "keywords": ["co phong", "heavenscale", "gu feng", "gufeng", "xayah", "wukong", "ngo khong", "lee sin", "janna"],
        "key_champion_ids": ["DA_Xayah19", "DA_Wukong19", "DA_LeeSin19", "DA_Janna19"],
        "key_trait_ids": ["DA_Heavenscale19"],
        "carries_and_tanks": "Chủ lực: Xayah (Shojin + Vô Cực + Cung Xanh) & Lee Sin (Huyết Kiếm + Quyền Năng) · Tank: Ngộ Không (giữa cụm tuyến trước địch) · Hỗ trợ: Janna (C2/C6).",
        "strategy": "Lên Lv.8 ổn định Ngộ Không + Xayah 2★ rồi kẹp Janna & Lee Sin kích 4 Cổ Phong. Luôn đặt Ngộ Không tiếp giáp nhiều tướng địch nhất để cướp Giáp/Kháng Phép và đặt Janna ở C2/C6.",
        "win_condition": "4 Cổ Phong hoàn chỉnh với Xayah 2★, Lee Sin 2★ và Ngộ Không 2★ full đồ Tank.",
    },
]

FLEX_TANKS_RAW: dict[str, list[dict[str, str]]] = {
    "top_flex": [
        {
            "champion_id": "DA_Amumu19",
            "note": "Tank Flex 3 vàng số 1: tạo lá chắn + choáng diện rộng, cực mạnh với Vương Miện Hoàng Gia / Giáp Tâm Linh; xếp góc hàng 1 làm off-tank choáng tuyến sau.",
        },
        {
            "champion_id": "DA_KSante19",
            "note": "Vệ Sĩ / Heartsteel siêu bền ở mốc 3 vàng; xếp đối diện Solo Tank đối thủ để đá văng tuyến đầu mở đường vào chủ lực.",
        },
        {
            "champion_id": "DA_Garen19",
            "note": "Synthwave / Biên Đạo 4 vàng rất lì đòn và dễ kẹp mọi bài; xếp cùng cánh Đấu Sĩ cận chiến địch để giảm tốc đánh.",
        },
        {
            "champion_id": "DA_Alistar19",
            "note": "Đồng Quê 4 vàng dễ mở khóa bằng bất kỳ trang bị Giáp Lưới nào trên Pháp Sư/Xạ Thủ (trừ Gnar & Jhin); xếp A2/A6 húc thẳng Carry địch.",
        },
        {
            "champion_id": "DA_Rell19",
            "note": "Tank 5 vàng cao cấp nhất cho bài Fast 9 / Exodia / R&B; Lời Thề Hộ Vệ giúp tung chiêu khống chế mở giao tranh cực sớm.",
        },
    ],
    "traps": [
        {
            "champion_id": "DA_Shyvana19",
            "note": "BẪY SOLO TANK: Shyvana thiên về gây sát thương hơn là chống chịu thuần nên rất dễ bốc hơi nếu đứng một mình — luôn kẹp thêm Tank chính tuyến trước.",
        },
        {
            "champion_id": "DA_DrMundo19",
            "note": "BẪY 1–2 VÒNG ĐẦU: Dr. Mundo rất yếu ở 1–2 round đầu khi chưa kịp tích Máu — hãy đặt giữa hàng 1 cho tích máu trước vài vòng rồi mới chuyển bộ đồ Tank chính sang.",
        },
    ],
}

# =============================================================================
# SECTION 4: POSITIONING (19 RULES) & COUNTER-POSITIONING (4 RULES)
# =============================================================================

POSITIONING_RULES_RAW: list[dict[str, Any]] = [
    {
        "id": "pos_alistar",
        "scope": "champion",
        "champion_ids": ["DA_Alistar19"],
        "trait_ids": [],
        "hex_hint": "A2 / A6",
        "title": "Alistar: xếp A2 hoặc A6 cùng cánh Carry địch",
        "tip": "Đặt Alistar ở ô A2 hoặc A6 cùng phía với chủ lực đối thủ để cú húc đi thẳng vào tuyến sau và làm gián đoạn sát thương địch.",
    },
    {
        "id": "pos_locke",
        "scope": "champion",
        "champion_ids": ["DA_Locke19"],
        "trait_ids": [],
        "hex_hint": "A3 / A5",
        "title": "Locke: xếp A3 hoặc A5 tỉa góc tuyến sau",
        "tip": "Đặt Locke ở A3 hoặc A5 để nhắm tỉa chuẩn xác vào góc chủ lực đối thủ (đặc biệt hiệu quả khi địch đặt chủ lực trên Ô Quản Lý).",
    },
    {
        "id": "pos_janna",
        "scope": "champion",
        "champion_ids": ["DA_Janna19"],
        "trait_ids": [],
        "hex_hint": "C2 / C6",
        "title": "Janna: xếp C2 hoặc C6 quét trọn cả 3 ô góc tuyến sau",
        "tip": "Đặt Janna tại C2 hoặc C6 để đường lốc xoáy quét trúng toàn bộ 3 ô góc hàng sau của đối thủ.",
    },
    {
        "id": "pos_kayn_heartsteel",
        "scope": "champion",
        "champion_ids": ["DA_Kayn19"],
        "trait_ids": ["DA_Heartsteel19"],
        "hex_hint": "Hàng 1 góc ngoài",
        "title": "Kayn (3 Heartsteel): xếp hàng 1 góc ngoài cùng cánh Carry địch",
        "tip": "Khi kích 3 Heartsteel, đặt Kayn ở ô ngoài cùng hàng 1 cùng phía chủ lực địch để lướt vòng ra sau tuyến đầu.",
    },
    {
        "id": "pos_elise_amumu",
        "scope": "champion",
        "champion_ids": ["DA_Elise19", "DA_Amumu19"],
        "trait_ids": [],
        "hex_hint": "Hàng 1 góc ngoài",
        "title": "Elise đầu/giữa trận & Amumu Off-Tank: hàng 1 góc ngoài choáng tuyến sau",
        "tip": "Xếp Elise (đặc biệt cầm Lời Thề Hộ Vệ ở đầu/giữa trận) hoặc Amumu off-tank tại hàng 1 góc ngoài để làm choáng thẳng tuyến sau đối thủ.",
    },
    {
        "id": "pos_bard",
        "scope": "champion",
        "champion_ids": ["DA_Bard19"],
        "trait_ids": [],
        "hex_hint": "Chéo góc Carry địch",
        "title": "Bard: xếp chéo góc chủ lực địch (khắc chế Beach Pop đứng tụm)",
        "tip": "Đặt Bard ở góc chéo đối diện với chủ lực đối thủ để đường kỹ năng đi qua tối đa mục tiêu — cực kỳ lợi hại trước đội hình Beach Pop đứng cụm.",
    },
    {
        "id": "pos_graves",
        "scope": "champion",
        "champion_ids": ["DA_Graves19"],
        "trait_ids": [],
        "hex_hint": "Cánh Tank yếu địch",
        "title": "Graves: xếp phía Tank yếu hơn của địch để reset nhanh",
        "tip": "Luôn hướng Graves sang cánh có Tank mỏng hơn của đối thủ để hạ gục sớm, tạo đà đẩy sâu vào hàng sau.",
    },
    {
        "id": "pos_mel_tristana",
        "scope": "champion",
        "champion_ids": ["DA_Mel19", "DA_Tristana19"],
        "trait_ids": [],
        "hex_hint": "Cùng cánh Carry địch",
        "title": "Mel / Tristana: xếp cùng cánh chủ lực địch (3 mục tiêu gần nhất)",
        "tip": "Kỹ năng của Mel và Tristana chọn 3 mục tiêu gần nhất — đặt cùng phía với chủ lực đối thủ để sát thương chạm tới tuyến sau sớm nhất.",
    },
    {
        "id": "pos_camille",
        "scope": "champion",
        "champion_ids": ["DA_Camille19"],
        "trait_ids": [],
        "hex_hint": "1 cột sau Camille",
        "title": "Camille: đặt sát thương phụ thẳng 1 cột ngay phía sau Camille",
        "tip": "Xếp tướng gây sát thương phụ thẳng hàng dọc ngay sau lưng Camille để dồn cùng mục tiêu và tối ưu hóa giá trị kỹ năng.",
    },
    {
        "id": "pos_zoe_carry",
        "scope": "champion",
        "champion_ids": ["DA_Zoe19"],
        "trait_ids": [],
        "hex_hint": "Tách Tank 2 góc",
        "title": "Zoe chủ lực: tách Tank ra 2 góc tuyến trước",
        "tip": "Khi chơi Zoe carry, chia đôi Tank sang 2 góc hàng đầu để kéo giãn đội hình địch, mở khe cho kỹ năng của Zoe lách thẳng vào chủ lực đối thủ.",
    },
    {
        "id": "pos_ksante",
        "scope": "champion",
        "champion_ids": ["DA_KSante19"],
        "trait_ids": [],
        "hex_hint": "Đối diện Solo Tank địch",
        "title": "K'Sante: xếp thẳng mặt Solo Tank đối thủ để đá văng",
        "tip": "Đặt K'Sante trực diện với Solo Tank của đối thủ để đẩy lùi Tank chính ra khỏi giao tranh, ép chủ lực mình đánh thẳng hàng sau địch.",
    },
    {
        "id": "pos_wukong",
        "scope": "champion",
        "champion_ids": ["DA_Wukong19"],
        "trait_ids": [],
        "hex_hint": "Giữa cụm tuyến trước địch",
        "title": "Ngộ Không: xếp sát tối đa tuyến trước địch để cướp Giáp/Kháng Phép",
        "tip": "Đặt Ngộ Không ở vị trí tiếp giáp nhiều tướng hàng đầu đối thủ nhất có thể nhằm đánh cắp tối đa chỉ số chống chịu.",
    },
    {
        "id": "pos_annie",
        "scope": "champion",
        "champion_ids": ["DA_Annie19"],
        "trait_ids": [],
        "hex_hint": "Chếch trước Tank chính",
        "title": "Annie: đặt ngay trước Tank chính hơi chếch để nhận aggro tung chiêu sớm",
        "tip": "Xếp Annie ngay phía trước Tank chính lệch nhẹ góc để nhận đòn sớm, tích nhanh năng lượng kích hoạt chiêu đốt diện rộng.",
    },
    {
        "id": "pos_as_slow_debuff",
        "scope": "champion",
        "champion_ids": ["DA_Lillia19", "DA_Garen19", "DA_Yorick19", "DA_Varus19"],
        "trait_ids": [],
        "hex_hint": "Cùng cánh Đấu Sĩ địch",
        "title": "Lillia / Garen / Yorick / Varus: xếp cùng cánh chủ lực cận chiến địch",
        "tip": "Đặt cùng phía với Đấu Sĩ / chủ lực cận chiến đối thủ để tung hiệu ứng suy yếu và làm chậm tốc đánh ngay đầu giao tranh.",
    },
    {
        "id": "pos_mr_shred_cluster",
        "scope": "champion",
        "champion_ids": ["DA_Yuumi19", "DA_Leona19", "DA_Malzahar19"],
        "trait_ids": [],
        "hex_hint": "Cạnh chủ lực Phép khác",
        "title": "Yuumi / Leona / Malzahar: xếp cạnh nguồn sát thương phép khác",
        "tip": "Đặt Yuumi, Leona hoặc Malzahar gần các chủ lực phép khác trong đội để đồng bộ mục tiêu hưởng hiệu ứng trừ Kháng Phép.",
    },
    {
        "id": "pos_trickshot_bounce",
        "scope": "trait",
        "champion_ids": ["DA_Samira19", "DA_Draven19", "DA_Kaisa19", "DA_Vayne19", "DA_TwistedFate19"],
        "trait_ids": ["DA_Trickshot19"],
        "hex_hint": "Cùng cánh Carry địch",
        "title": "Xạ Thuật Sư (Trickshot): xếp cùng cánh chủ lực địch để đạn nảy vào góc",
        "tip": "Đặt chủ lực Xạ Thuật Sư cùng phía với chủ lực đối thủ để đòn đánh/kỹ năng nảy lan thẳng vào góc tuyến sau.",
    },
    {
        "id": "pos_taliyah_row23",
        "scope": "champion",
        "champion_ids": ["DA_Taliyah19"],
        "trait_ids": ["DA_OceanSong19"],
        "hex_hint": "Hàng 2 / Hàng 3",
        "title": "Taliyah: xếp hàng 2 hoặc 3 nếu ô Beach Pop bị chặn",
        "tip": "Không ngại xếp Taliyah lên hàng 2 hoặc hàng 3 khi ô Beach Pop bị kẹt — ở lần tung chiêu thứ 3, Taliyah tự lướt ra vị trí an toàn.",
    },
    {
        "id": "pos_aurora_anywhere",
        "scope": "champion",
        "champion_ids": ["DA_Aurora19"],
        "trait_ids": [],
        "hex_hint": "Linh hoạt mọi ô",
        "title": "Aurora: có thể xếp ở bất kỳ vị trí nào",
        "tip": "Aurora không phụ thuộc góc cố định — linh hoạt đổi vị trí để né kỹ năng diện rộng hoặc lốc của Janna/Locke.",
    },
    {
        "id": "pos_evelynn_bodyblock",
        "scope": "champion",
        "champion_ids": ["DA_Evelynn19"],
        "trait_ids": [],
        "hex_hint": "Góc chặn đường cận chiến",
        "title": "Evelynn: xếp ở góc có thể chặn đường di chuyển tướng cận chiến địch",
        "tip": "Tận dụng vị trí góc của Evelynn để body-block đường áp sát của Đấu Sĩ/Sát Thủ cận chiến đối thủ.",
    },
]

COUNTER_POSITIONING_RAW: list[dict[str, Any]] = [
    {
        "id": "counter_viego_smeech",
        "against": "Viego / Smeech cuối trận",
        "champion_ids": ["DA_Viego19", "DA_Smeech19"],
        "trait_ids": ["DA_Mosher19"],
        "tip": "KHÔNG xếp Solo Tank — hãy đặt một Tank ở Hàng 1 Cột 3 (A3/A5) cùng cánh với chủ lực để chặn hướng lao vào và ngắt chuỗi dứt điểm của Viego/Smeech.",
    },
    {
        "id": "counter_locke_janna_alistar_manager",
        "against": "Locke / Janna / Alistar vs Ô Quản Lý",
        "champion_ids": ["DA_Locke19", "DA_Janna19", "DA_Alistar19"],
        "trait_ids": ["DA_Manager19"],
        "tip": "Ở cuối trận, chủ động di chuyển chủ lực ra khỏi Ô Quản Lý (Manager hex) nếu lobby có nhà cầm Locke (A3/A5), Janna (C2/C6) hoặc Alistar (A2/A6) canh sẵn góc.",
    },
    {
        "id": "counter_draven_spread",
        "against": "Draven",
        "champion_ids": ["DA_Draven19"],
        "trait_ids": ["DA_Illbeats19", "DA_Trickshot19"],
        "tip": "Xếp đội hình dàn trải tách rời (kiểu Đơn Độc / Lone Hero) để hạn chế tối đa sát thương xuyên và nảy rìu của Draven.",
    },
    {
        "id": "counter_syndra_bait",
        "against": "Syndra",
        "champion_ids": ["DA_Syndra19"],
        "trait_ids": ["DA_OceanSong19"],
        "tip": "Đặt một tướng tuyến sau sắp chết cầm sẵn 1 mảnh trang bị lẻ ở gần góc để làm mồi hứng loạt cầu của Syndra, bảo vệ an toàn cho chủ lực chính.",
    },
]

# =============================================================================
# SECTION 5: COMPLETE PER-COST BIS DATABASE (ALL 94 SET 19 CHAMPIONS)
# =============================================================================

CHAMPION_BIS_RAW: dict[str, dict[str, Any]] = {
    # --- 1-COST (15) ---
    "DA_Elise19": {
        "items": ["DA_ProtectorsVow", "DA_GargoyleStoneplate", "DA_Crownguard"],
        "alt_items": ["DA_JeweledGauntlet", "DA_HandOfJustice", "DA_Bloodthirster"],
        "avoid_items": [],
        "note": "Đầu/giữa trận xếp hàng 1 góc ngoài cầm Lời Thề Hộ Vệ để làm choáng thẳng tuyến sau đối thủ.",
    },
    "DA_Gnar19": {
        "items": ["DA_JeweledGauntlet", "DA_Morellonomicon", "DA_GuinsoosRageblade"],
        "alt_items": ["DA_Artifact_GamblersBlade", "DA_RabadonsDeathcap", "DA_VoidStaff"],
        "avoid_items": [],
        "note": "Giữ đồ SMPT đầu/giữa trận cực khỏe vì SMPT tăng tốc cộng dồn Tốc Đánh nội tại; in vàng với Kiếm Của Tay Bạc; KHÔNG dùng mở khóa Alistar.",
    },
    "DA_Katarina19": {
        "items": ["DA_JeweledGauntlet", "DA_HandOfJustice", "DA_Bloodthirster"],
        "alt_items": ["DA_TitansResolve", "DA_EdgeOfNight"],
        "avoid_items": ["DA_GuinsoosRageblade", "DA_RedBuff"],
        "note": "Lựa chọn hàng đầu cho Lõi Tôi Thăng Cấp Một Mình; thuộc Đồ Tể nên tránh ghép sớm Cuồng Đao / Bùa Đỏ.",
    },
    "DA_Kayn19": {
        "items": ["DA_Bloodthirster", "DA_InfinityEdge", "DA_SteraksGage"],
        "alt_items": ["DA_TitansResolve", "DA_HandOfJustice"],
        "avoid_items": ["DA_GuinsoosRageblade", "DA_RedBuff"],
        "note": "Khi kích 3 Heartsteel, xếp hàng 1 góc ngoài cùng cánh Carry địch để bọc hậu; tránh đồ tốc đánh sớm trên Đồ Tể.",
    },
    "DA_Kennen19": {
        "items": ["DA_Crownguard", "DA_GargoyleStoneplate", "DA_Bloodthirster"],
        "alt_items": ["DA_TitansResolve", "DA_JeweledGauntlet", "DA_IonicSpark"],
        "avoid_items": [],
        "note": "Kennen 1 vàng solo trọn cả 3 vòng quái PvE không cần đồ; Kennen 2★ cực mạnh với Lõi Tôi Thăng Cấp Một Mình.",
    },
    "DA_Kobuko19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Tank mở khóa tuyến trước của bài Hyperpop (Ziggs → Teemo), tận dụng tốt Vương Miện Hoàng Gia + Giáp Tâm Linh.",
    },
    "DA_Lillia19": {
        "items": ["DA_Crownguard", "DA_TitansResolve", "DA_Bloodthirster"],
        "alt_items": ["DA_ArchangelsStaff", "DA_GargoyleStoneplate", "DA_SpiritVisage"],
        "avoid_items": [],
        "note": "Tank tỉ lệ SMPT cực hợp Quyền Năng Khổng Lồ mới; xếp cùng cánh Đấu Sĩ cận chiến địch để giảm tốc đánh.",
    },
    "DA_Neeko19": {
        "items": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
        "alt_items": ["DA_SpearOfShojin", "DA_StrikersFlail", "DA_VoidStaff"],
        "avoid_items": [],
        "note": "Tướng 1 vàng giữ đồ phép chuẩn cho K/DA, 5 Phi Thường và bài Seraphine Reroll 3★.",
    },
    "DA_Olaf19": {
        "items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
        "alt_items": ["DA_WarmogsArmor", "DA_InfinityEdge", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Tướng 1 vàng 3 tộc hệ (Pentakill / Rock / Dũng Sĩ) giữ máu và cầm hộ đồ Đấu Sĩ cực chắc đầu trận.",
    },
    "DA_Sett19": {
        "items": ["DA_WarmogsArmor", "DA_GargoyleStoneplate", "DA_Evenshroud"],
        "alt_items": ["DA_SunfireCape", "DA_SteraksGage", "DA_TitansResolve"],
        "avoid_items": [],
        "note": "Tank Heartsteel giữ đồ thủ, trừ giáp và giảm hồi máu rất tốt đầu trận.",
    },
    "DA_Taric19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_SunfireCape", "DA_Evenshroud"],
        "avoid_items": [],
        "note": "Tank tạo lá chắn Beach Pop đầu trận cực hợp Vương Miện Hoàng Gia (+25% hiệu lực khiên/hồi máu).",
    },
    "DA_Varus19": {
        "items": ["DA_InfinityEdge", "DA_LastWhisper", "DA_SpearOfShojin"],
        "alt_items": ["DA_BlueBuff", "DA_StrikersFlail", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Xếp cùng cánh Đấu Sĩ cận chiến địch để áp hiệu ứng làm chậm tốc đánh / suy yếu từ đầu giao tranh.",
    },
    "DA_Yunara19": {
        "items": ["DA_GuinsoosRageblade", "DA_LastWhisper", "DA_InfinityEdge"],
        "alt_items": ["DA_RedBuff", "DA_StrikersFlail", "DA_KrakensFury"],
        "avoid_items": [],
        "note": "Xạ thủ 1 vàng Ionic Spark / Tốc Kích giữ đồ tốc đánh rất mượt trước khi chuyển sang Jinx, Vayne hoặc Zeri.",
    },
    "DA_Ziggs19": {
        "items": ["DA_GuinsoosRageblade", "DA_JeweledGauntlet", "DA_Morellonomicon"],
        "alt_items": ["DA_VoidStaff", "DA_SpearOfShojin", "DA_RabadonsDeathcap"],
        "avoid_items": [],
        "note": "Chủ lực giữ đồ đầu–giữa trận cho bài Hyperpop rồi chuyển giao bộ đồ phép sang Teemo cuối trận.",
    },
    "DA_Zoe19": {
        "items": ["DA_SpearOfShojin", "DA_JeweledGauntlet", "DA_Morellonomicon"],
        "alt_items": ["DA_VoidStaff", "DA_StrikersFlail", "DA_RabadonsDeathcap"],
        "avoid_items": ["DA_BlueBuff"],
        "note": "Khi chơi Zoe chủ lực, tách Tank ra 2 góc tuyến trước để kỹ năng lách thẳng vào chủ lực địch; Beach Pop ưu tiên Shojin hơn Bùa Xanh.",
    },
    # --- 2-COST (18) ---
    "DA_Annie19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_IonicSpark", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Xếp ngay trước Tank chính hơi chếch góc để nhận đòn đầu tiên giúp tung chiêu đốt cực sớm.",
    },
    "DA_Ashe19": {
        "items": ["DA_GuinsoosRageblade", "DA_InfinityEdge", "DA_LastWhisper"],
        "alt_items": ["DA_RedBuff", "DA_StrikersFlail", "DA_Deathblade"],
        "avoid_items": ["DA_BlueBuff"],
        "note": "Mở khóa ngay từ vòng quái PvE; tướng giữ đồ SMCK / Tốc Đánh hàng đầu giai đoạn đầu–giữa trận.",
    },
    "DA_Camille19": {
        "items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
        "alt_items": ["DA_HandOfJustice", "DA_InfinityEdge"],
        "avoid_items": ["DA_GuinsoosRageblade", "DA_RedBuff"],
        "note": "Đặt nguồn sát thương phụ thẳng 1 cột ngay sau Camille; tránh slam sớm Cuồng Đao / Bùa Đỏ trên Đồ Tể.",
    },
    "DA_Ezreal19": {
        "items": ["DA_BlueBuff", "DA_InfinityEdge", "DA_LastWhisper"],
        "alt_items": ["DA_SpearOfShojin", "DA_StrikersFlail", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Tướng giữ đồ AD kỹ năng và Bùa Xanh đầu trận rất khỏe trong khung Heartsteel.",
    },
    "DA_Gragas19": {
        "items": ["DA_Crownguard", "DA_GargoyleStoneplate", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_IonicSpark", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Tank hồi máu K/DA / Dũng Sĩ cực kỳ bền bỉ với Vương Miện Hoàng Gia + Giáp Tâm Linh.",
    },
    "DA_Illaoi19": {
        "items": ["DA_Crownguard", "DA_GargoyleStoneplate", "DA_ProtectorsVow"],
        "alt_items": ["DA_SpiritVisage", "DA_WarmogsArmor", "DA_IonicSpark"],
        "avoid_items": [],
        "note": "Tank tuyến trước cốt lõi của bài Illbeats, tận dụng rất tốt Vương Miện Hoàng Gia và Lời Thề Hộ Vệ.",
    },
    "DA_Jax19": {
        "items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_GuinsoosRageblade"],
        "alt_items": [
            "DA_SpearOfShojin",
            "DA_Artifact_RapidFireCannon",
            "DA_Artifact_LichBane",
            "DA_Artifact_Dawncore",
            "DA_Artifact_WitsEnd",
            "DA_Artifact_SeekersArmguard",
        ],
        "avoid_items": [],
        "note": "Chủ lực Vệ Sĩ Reroll: dùng cực tốt gần như mọi Tạo Tác và cặp Cuồng Đao + Shojin khi có Lõi Giọt Lệ Bi Ai / Ma Thuật Đan Kết.",
    },
    "DA_Karthus19": {
        "items": ["DA_JeweledGauntlet", "DA_RabadonsDeathcap", "DA_StrikersFlail"],
        "alt_items": ["DA_VoidStaff", "DA_Morellonomicon"],
        "avoid_items": ["DA_SpearOfShojin", "DA_BlueBuff"],
        "note": "Ưu tiên tối đa đồ SMPT dồn sát thương (Găng Bảo Thạch, Mũ Phù Thủy, Chùy Đoản Côn) — tránh lắp Shojin hay Bùa Xanh làm hụt sát thương kết liễu.",
    },
    "DA_Lucian19": {
        "items": ["DA_InfinityEdge", "DA_LastWhisper", "DA_RedBuff"],
        "alt_items": ["DA_BlueBuff", "DA_StrikersFlail", "DA_SpearOfShojin"],
        "avoid_items": [],
        "note": "Có thể xếp hàng đầu khi lấy Lõi Giữ Vững Hàng Ngũ / Tập Chịu Đòn vì kỹ năng tự lướt lùi về vị trí an toàn.",
    },
    "DA_Lulu19": {
        "items": ["DA_BlueBuff", "DA_Morellonomicon", "DA_VoidStaff"],
        "alt_items": ["DA_SpearOfShojin", "DA_LastWhisper", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Kỹ năng buff của Lulu kế thừa hiệu ứng trang bị trên người cô — ưu tiên đồ hồi năng lượng + Quỷ Thư Morello, Trượng Hư Vô, Cung Xanh.",
    },
    "DA_Lux19": {
        "items": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_StrikersFlail"],
        "alt_items": ["DA_SpearOfShojin", "DA_Morellonomicon", "DA_VoidStaff"],
        "avoid_items": [],
        "note": "Pháp sư 2 vàng giữ đồ phép chuẩn cho bài Ionic Spark và 5 Phi Thường.",
    },
    "DA_Nasus19": {
        "items": ["DA_Crownguard", "DA_SpiritVisage", "DA_WarmogsArmor"],
        "alt_items": ["DA_GargoyleStoneplate", "DA_IonicSpark", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Tank Vệ Sĩ / Cổ Điển hồi máu mạnh theo giao tranh dài, cực hợp Vương Miện Hoàng Gia + Giáp Tâm Linh.",
    },
    "DA_Qiyana19": {
        "items": ["DA_Deathblade", "DA_Bloodthirster", "DA_EdgeOfNight"],
        "alt_items": ["DA_TitansResolve", "DA_HandOfJustice", "DA_BlueBuff"],
        "avoid_items": ["DA_InfinityEdge"],
        "note": "Kiếm Tử Thần mạnh hơn Vô Cực Kiếm trên Qiyana; đầu trận lắp hồi năng lượng + sinh tồn để đánh chuỗi thua farm vàng hoặc Tôi Thăng Cấp Một Mình.",
    },
    "DA_RenataGlasc19": {
        "items": ["DA_BlueBuff", "DA_Morellonomicon", "DA_VoidStaff"],
        "alt_items": ["DA_SpearOfShojin", "DA_ArchangelsStaff", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Chủ lực phép Vệ Sĩ Reroll: Bùa Xanh + Quỷ Thư Morello + Trượng Hư Vô đốt và giảm hồi máu toàn tuyến trước địch.",
    },
    "DA_Renekton19": {
        "items": ["DA_SpiritVisage", "DA_SteraksGage", "DA_TitansResolve"],
        "alt_items": ["DA_Bloodthirster", "DA_WarmogsArmor", "DA_Crownguard"],
        "avoid_items": [],
        "note": "Tank/Đấu sĩ Beach Pop rất bền bỉ ở giai đoạn đầu–giữa trận.",
    },
    "DA_Samira19": {
        "items": ["DA_InfinityEdge", "DA_LastWhisper", "DA_StrikersFlail"],
        "alt_items": ["DA_SpearOfShojin", "DA_BlueBuff", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Tướng 2g 3 tộc hệ làm cầu nối mở khóa Evelynn & Vayne cực nhanh; xếp cùng cánh Carry địch khi kích Xạ Thuật Sư.",
    },
    "DA_Seraphine19_Indie": {
        "items": ["DA_BlueBuff", "DA_Morellonomicon", "DA_VoidStaff"],
        "alt_items": ["DA_SpearOfShojin", "DA_JeweledGauntlet", "DA_ArchangelsStaff"],
        "avoid_items": [],
        "note": "Hack ngân hàng từ 3-2: tỷ lệ rất cao tặng đúng tướng vừa ra sân vòng trước; giữ tướng 3★ trên hàng chờ vẫn sinh Duplicator.",
    },
    "DA_Tristana19": {
        "items": ["DA_InfinityEdge", "DA_LastWhisper", "DA_StrikersFlail"],
        "alt_items": ["DA_BlueBuff", "DA_SpearOfShojin", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Xếp cùng cánh Carry địch vì kỹ năng nhắm vào 3 mục tiêu gần nhất.",
    },
    # --- 3-COST (16) ---
    "DA_Amumu19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_IonicSpark", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Top 5 Flex Tank 3 vàng: làm off-tank hãy xếp hàng 1 góc ngoài để làm choáng thẳng tuyến sau đối thủ.",
    },
    "DA_Bard19": {
        "items": ["DA_SpearOfShojin", "DA_Morellonomicon", "DA_VoidStaff"],
        "alt_items": ["DA_GuinsoosRageblade", "DA_JeweledGauntlet", "DA_RabadonsDeathcap"],
        "avoid_items": [],
        "note": "Xếp chéo góc Carry địch (khắc chế Beach Pop đứng tụm); giúp sửa XP lẻ từ Quá Tải Tư Duy / Thông Thoáng / Kiên Nhẫn Học Tập.",
    },
    "DA_Braum19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_SunfireCape", "DA_BrambleVest"],
        "avoid_items": [],
        "note": "Tank tuyến trước vững chắc của Illbeats và Dũng Sĩ, cực hợp Vương Miện Hoàng Gia + Giáp Tâm Linh.",
    },
    "DA_Briar19": {
        "items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
        "alt_items": ["DA_InfinityEdge", "DA_Deathblade", "DA_HandOfJustice"],
        "avoid_items": ["DA_GuinsoosRageblade", "DA_RedBuff"],
        "note": "Sát thủ/Đấu sĩ Đồ Tể 3 vàng; tránh Cuồng Đao / Bùa Đỏ vì Đồ Tể đã cộng sẵn tốc đánh.",
    },
    "DA_Draven19": {
        "items": ["DA_InfinityEdge", "DA_BlueBuff", "DA_LastWhisper"],
        "alt_items": ["DA_SpearOfShojin", "DA_StrikersFlail", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Chủ lực Illbeats / Xạ Thuật Sư; xếp cùng cánh Carry địch để tận dụng góc nảy rìu và đạn Xạ Thuật Sư.",
    },
    "DA_Ekko19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_Evenshroud", "DA_IonicSpark"],
        "avoid_items": [],
        "note": "Solo Tank cốt lõi của đội hình 5 Phi Thường; combo Thú Tượng + Vương Miện Hoàng Gia + Giáp Tâm Linh câu giờ cực lâu.",
    },
    "DA_Evelynn19": {
        "items": ["DA_JeweledGauntlet", "DA_HandOfJustice", "DA_Bloodthirster"],
        "alt_items": ["DA_StrikersFlail", "DA_TitansResolve", "DA_RabadonsDeathcap"],
        "avoid_items": [],
        "note": "Chủ lực K/DA Reroll (dùng Samira mở khóa sớm); xếp ở góc có thể body-block đường đi của tướng cận chiến địch.",
    },
    "DA_Galio19": {
        "items": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_WarmogsArmor"],
        "alt_items": ["DA_Crownguard", "DA_ProtectorsVow", "DA_BrambleVest"],
        "avoid_items": [],
        "note": "Tank Jazz / Hát Chính ổn định tuyến trước ở Stage 3–4.",
    },
    "DA_KSante19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_WarmogsArmor"],
        "alt_items": ["DA_SpiritVisage", "DA_Evenshroud", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Top 5 Flex Tank 3 vàng: xếp trực diện Solo Tank đối thủ để đá văng Tank chính ra khỏi giao tranh.",
    },
    "DA_Kaisa19": {
        "items": ["DA_GuinsoosRageblade", "DA_LastWhisper", "DA_InfinityEdge"],
        "alt_items": ["DA_SpearOfShojin", "DA_Artifact_GamblersBlade", "DA_StrikersFlail"],
        "avoid_items": [],
        "note": "Chủ lực Xạ Thuật Sư / K/DA; thành máy in vàng với Kiếm Của Tay Bạc và cực mạnh với Cuồng Đao + Shojin khi có Giọt Lệ / Ma Thuật Đan Kết.",
    },
    "DA_Malzahar19": {
        "items": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
        "alt_items": ["DA_VoidStaff", "DA_RabadonsDeathcap", "DA_StrikersFlail"],
        "avoid_items": [],
        "note": "Chủ lực phép 5 Phi Thường; xếp cạnh nguồn sát thương phép khác để đồng bộ hiệu ứng trừ Kháng Phép.",
    },
    "DA_Senna19": {
        "items": ["DA_BlueBuff", "DA_SpearOfShojin", "DA_InfinityEdge"],
        "alt_items": ["DA_AdaptiveHelm", "DA_LastWhisper", "DA_StrikersFlail"],
        "avoid_items": [],
        "note": "Chủ lực True Damage Mặt B: có thể lắp 2 món hồi năng lượng để tung chiêu liên hoàn gần như không cần đánh thường.",
    },
    "DA_Swain19": {
        "items": ["DA_Crownguard", "DA_GargoyleStoneplate", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_IonicSpark", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Tank hồi máu Rock / Pháp Sư hưởng lợi cực lớn từ Vương Miện Hoàng Gia + Giáp Tâm Linh.",
    },
    "DA_Syndra19": {
        "items": ["DA_SpearOfShojin", "DA_JeweledGauntlet", "DA_StrikersFlail"],
        "alt_items": ["DA_VoidStaff", "DA_RabadonsDeathcap", "DA_Morellonomicon"],
        "avoid_items": ["DA_BlueBuff"],
        "note": "Chủ lực phép Beach Pop / Biên Đạo; Beach Pop đã tự hỗ trợ năng lượng nên Shojin tối ưu hơn Bùa Xanh.",
    },
    "DA_Tibbers19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_IonicSpark"],
        "alt_items": ["DA_WarmogsArmor", "DA_SpiritVisage", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Tank mở khóa của Ionic Spark / Vệ Sĩ giúp đội hình không bị mỏng tuyến trước thay cho Shyvana.",
    },
    "DA_Viego19": {
        "items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
        "alt_items": ["DA_InfinityEdge", "DA_ThiefsGloves", "DA_HandOfJustice"],
        "avoid_items": ["DA_GuinsoosRageblade", "DA_RedBuff"],
        "note": "Chủ lực Pentakill / Viego Snowball: thuộc Đồ Tể nên tránh ghép Cuồng Đao / Bùa Đỏ, ưu tiên Huyết Kiếm + Quyền Năng Khổng Lồ.",
    },
    # --- 4-COST (22) ---
    "DA_19_Ahri": {
        "items": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_StrikersFlail"],
        "alt_items": ["DA_SpearOfShojin", "DA_VoidStaff", "DA_RabadonsDeathcap"],
        "avoid_items": [],
        "note": "Chủ lực phép K/DA / Biên Đạo: Bùa Xanh mới giúp Ahri mở chiêu dồn sát thương đơn mục tiêu cực nhanh.",
    },
    "DA_Alistar19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_ProtectorsVow"],
        "alt_items": ["DA_WarmogsArmor", "DA_SpiritVisage", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Top 5 Flex Tank 4 vàng: mở khóa bằng mọi đồ Giáp Lưới trên Pháp Sư/Xạ Thủ (trừ Gnar & Jhin); xếp A2/A6 cùng cánh Carry địch.",
    },
    "DA_Alune19": {
        "items": ["DA_BlueBuff", "DA_Morellonomicon", "DA_JeweledGauntlet"],
        "alt_items": ["DA_VoidStaff", "DA_ArchangelsStaff", "DA_SpearOfShojin"],
        "avoid_items": [],
        "note": "Chủ lực phép 5 Phi Thường / Quản Lý / Heartsteel; Bùa Xanh + Quỷ Thư Morello kiểm soát diện rộng xuất sắc.",
    },
    "DA_Aurora19": {
        "items": ["DA_SpearOfShojin", "DA_Morellonomicon", "DA_VoidStaff"],
        "alt_items": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Chủ lực phép Ionic Spark / Ngoại Đạo; xếp linh hoạt ở bất kỳ ô nào trên bàn cờ.",
    },
    "DA_Garen19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SteraksGage"],
        "alt_items": ["DA_SpiritVisage", "DA_Evenshroud", "DA_WarmogsArmor"],
        "avoid_items": [],
        "note": "Top 5 Flex Tank 4 vàng: xếp cùng cánh Đấu Sĩ cận chiến địch để giảm tốc đánh và càn lướt.",
    },
    "DA_Graves19": {
        "items": ["DA_Bloodthirster", "DA_SteraksGage", "DA_TitansResolve"],
        "alt_items": [
            "DA_Artifact_HellfireHatchet",
            "DA_Artifact_TitanicHydra",
            "DA_Artifact_WitsEnd",
            "DA_Swiftstriker19_Emblem",
            "DA_HandOfJustice",
        ],
        "avoid_items": [],
        "note": "5 viên đạn kích hoạt mọi hiệu ứng on-hit (Rìu Hỏa Ngục, Rìu Đại Mãng Xà, Đao Tím, Ấn Tốc Kích); xếp phía Tank yếu địch để reset nhanh.",
    },
    "DA_Jhin19": {
        "items": ["DA_InfinityEdge", "DA_LastWhisper", "DA_StrikersFlail"],
        "alt_items": ["DA_Deathblade", "DA_GiantSlayer", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Chủ lực vật lý bài Cổ Điển; lưu ý KHÔNG dùng Jhin để kích điều kiện mở khóa Alistar.",
    },
    "DA_Jinx19": {
        "items": ["DA_GuinsoosRageblade", "DA_InfinityEdge", "DA_LastWhisper"],
        "alt_items": ["DA_RedBuff", "DA_StrikersFlail", "DA_KrakensFury"],
        "avoid_items": [],
        "note": "Xạ thủ chủ lực Ionic Spark / Hitmaker cần Cuồng Đao tích tốc đánh + bộ Vô Cực & Cung Xanh.",
    },
    "DA_Kayle19": {
        "items": ["DA_GuinsoosRageblade", "DA_JeweledGauntlet", "DA_VoidStaff"],
        "alt_items": ["DA_RedBuff", "DA_StrikersFlail", "DA_RabadonsDeathcap"],
        "avoid_items": [],
        "note": "Chủ lực phép đánh tay Pentakill / Tốc Kích; tối ưu khi đủ Cuồng Đao + Trượng Hư Vô / Găng Bảo Thạch.",
    },
    "DA_Leona19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_IonicSpark", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Tank K/DA / Vệ Sĩ / Quản Lý cực lì đòn với Vương Miện Hoàng Gia; xếp cạnh nguồn sát thương phép khác để đồng bộ trừ Kháng Phép.",
    },
    "DA_Locke19": {
        "items": ["DA_JeweledGauntlet", "DA_HandOfJustice", "DA_EdgeOfNight"],
        "alt_items": ["DA_StrikersFlail", "DA_RabadonsDeathcap", "DA_Bloodthirster"],
        "avoid_items": [],
        "note": "Sát thủ Rock 4 vàng: xếp A3 hoặc A5 để nhắm tỉa góc tuyến sau (khắc chế cực mạnh chủ lực đứng Ô Quản Lý).",
    },
    "DA_Mel19": {
        "items": ["DA_BlueBuff", "DA_Morellonomicon", "DA_VoidStaff"],
        "alt_items": ["DA_SpearOfShojin", "DA_JeweledGauntlet", "DA_ArchangelsStaff"],
        "avoid_items": [],
        "note": "Pháp sư R&B 4 vàng: xếp cùng cánh Carry địch vì kỹ năng chọn 3 mục tiêu gần nhất.",
    },
    "DA_Wukong19": {
        "items": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
        "alt_items": ["DA_WarmogsArmor", "DA_TitansResolve", "DA_Bloodthirster"],
        "avoid_items": [],
        "note": "Tank trụ cột bài Cổ Phong: xếp sát tối đa tướng tuyến trước đối thủ để cướp Giáp & Kháng Phép.",
    },
    "DA_Shyvana19": {
        "items": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
        "alt_items": ["DA_IonicSpark", "DA_TitansResolve", "DA_WarmogsArmor"],
        "avoid_items": [],
        "note": "CẢNH BÁO BẪY SOLO TANK: Shyvana thiên sát thương nên rất mỏng nếu đứng tank một mình — luôn kẹp cùng Tank cứng tuyến trước.",
    },
    "DA_Thresh19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_IonicSpark", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "Tank trụ cột bài Cổ Điển tận dụng cực mạnh bộ Vương Miện Hoàng Gia + Giáp Tâm Linh.",
    },
    "DA_Vayne19": {
        "items": ["DA_GuinsoosRageblade", "DA_LastWhisper", "DA_InfinityEdge"],
        "alt_items": ["DA_RedBuff", "DA_StrikersFlail", "DA_KrakensFury"],
        "avoid_items": [],
        "note": "Xạ thủ Rock / Xạ Thuật Sư (mở khóa nhanh bằng Samira); có thể xếp hàng đầu khi có Lõi Giữ Vững Hàng Ngũ / Tập Chịu Đòn vì tự lướt lùi an toàn.",
    },
    "DA_Xayah19": {
        "items": ["DA_SpearOfShojin", "DA_InfinityEdge", "DA_LastWhisper"],
        "alt_items": ["DA_StrikersFlail", "DA_RedBuff", "DA_Deathblade"],
        "avoid_items": [],
        "note": "Chủ lực vật lý bài Cổ Phong: Shojin + Vô Cực Kiếm + Cung Xanh tối ưu hóa lượng lông vũ dọn bàn.",
    },
    "DA_Yasuo19": {
        "items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
        "alt_items": ["DA_InfinityEdge", "DA_HandOfJustice", "DA_EdgeOfNight"],
        "avoid_items": ["DA_GuinsoosRageblade", "DA_RedBuff"],
        "note": "Đấu sĩ True Damage Mặt B / Đồ Tể: tận dụng Huyết Kiếm + Quyền Năng Khổng Lồ mới, tránh bẫy đồ tốc đánh Đồ Tể.",
    },
    "DA_Yone19": {
        "items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
        "alt_items": ["DA_InfinityEdge", "DA_EdgeOfNight", "DA_ThiefsGloves"],
        "avoid_items": ["DA_GuinsoosRageblade", "DA_RedBuff"],
        "note": "Đấu sĩ Heartsteel / Đồ Tể cực lỗi khi đi cùng Lõi Lấy Công Bù Thủ; tránh ghép Cuồng Đao / Bùa Đỏ.",
    },
    "DA_Yorick19": {
        "items": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_Crownguard"],
        "alt_items": ["DA_WarmogsArmor", "DA_Evenshroud", "DA_ProtectorsVow"],
        "avoid_items": [],
        "note": "Tank Pentakill / Dũng Sĩ: xếp cùng cánh Đấu Sĩ cận chiến địch để áp hiệu ứng giảm tốc đánh.",
    },
    "DA_Yuumi19": {
        "items": ["DA_Morellonomicon", "DA_VoidStaff", "DA_BlueBuff"],
        "alt_items": ["DA_SpearOfShojin", "DA_JeweledGauntlet", "DA_RabadonsDeathcap"],
        "avoid_items": [],
        "note": "Pháp sư Illbeats: xếp cạnh nguồn sát thương phép khác để đồng bộ mục tiêu trừ Kháng Phép.",
    },
    "DA_Zac19": {
        "items": ["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
        "alt_items": ["DA_WarmogsArmor", "DA_SunfireCape", "DA_IonicSpark"],
        "avoid_items": [],
        "note": "Tank chính Beach Pop / Dũng Sĩ cực kỳ bền bỉ với Vương Miện Hoàng Gia + Giáp Tâm Linh.",
    },
    # --- 5-COST (19) ---
    "DA_AkaliKDA19": {
        "items": ["DA_HandOfJustice", "DA_InfinityEdge", "DA_EdgeOfNight"],
        "alt_items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Sát thủ 5 vàng kết liễu tuyến sau của K/DA, cần hồi phục + né bị dồn sát thương ngược.",
    },
    "DA_Akali_TrueDamage19": {
        "items": ["DA_JeweledGauntlet", "DA_HandOfJustice", "DA_EdgeOfNight"],
        "alt_items": ["DA_Morellonomicon", "DA_Bloodthirster", "DA_IonicSpark"],
        "avoid_items": [],
        "note": "Chủ lực 5 vàng True Damage Mặt B với khả năng dồn sát thương phép diện rộng cực mạnh.",
    },
    "DA_Aphelios19": {
        "items": ["DA_GuinsoosRageblade", "DA_InfinityEdge", "DA_LastWhisper"],
        "alt_items": ["DA_RedBuff", "DA_StrikersFlail", "DA_KrakensFury"],
        "avoid_items": [],
        "note": "Xạ thủ 5 vàng Heartsteel cần Cuồng Đao tích tốc đánh kèm Vô Cực + Cung Xanh.",
    },
    "DA_DrMundo19": {
        "items": ["DA_GargoyleStoneplate", "DA_SpiritVisage", "DA_WarmogsArmor"],
        "alt_items": ["DA_Crownguard", "DA_ProtectorsVow", "DA_SunfireCape"],
        "avoid_items": [],
        "note": "LƯU Ý BẪY 1–2 VÒNG ĐẦU: Dr. Mundo yếu khi chưa tích đủ Máu — đặt giữa hàng 1 cho tích máu 1–2 round rồi mới chuyển đồ Tank chính sang.",
    },
    "DA_Gwen19": {
        "items": ["DA_JeweledGauntlet", "DA_Bloodthirster", "DA_TitansResolve"],
        "alt_items": ["DA_Morellonomicon", "DA_HandOfJustice", "DA_VoidStaff"],
        "avoid_items": [],
        "note": "Đấu sĩ phép Ionic Spark 5 vàng cực khỏe với bộ Huyết Kiếm + Quyền Năng Khổng Lồ mới.",
    },
    "DA_Janna19": {
        "items": ["DA_Morellonomicon", "DA_SpearOfShojin", "DA_VoidStaff"],
        "alt_items": ["DA_BlueBuff", "DA_AdaptiveHelm", "DA_ArchangelsStaff"],
        "avoid_items": [],
        "note": "Xếp cố định C2 hoặc C6 để lốc xoáy quét trọn cả 3 ô góc tuyến sau đối thủ.",
    },
    "DA_LeeSin19": {
        "items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_SteraksGage"],
        "alt_items": ["DA_EdgeOfNight", "DA_HandOfJustice", "DA_InfinityEdge"],
        "avoid_items": [],
        "note": "Đấu sĩ 5 vàng Cổ Phong bùng nổ với Huyết Kiếm (35% hút máu) và Quyền Năng Khổng Lồ miễn nhiễm khống chế.",
    },
    "DA_MissFortune19": {
        "items": ["DA_InfinityEdge", "DA_LastWhisper", "DA_SpearOfShojin"],
        "alt_items": ["DA_BlueBuff", "DA_StrikersFlail", "DA_RedBuff"],
        "avoid_items": [],
        "note": "Chủ lực 8-Bit / Hitmaker; cộng hưởng lớn với Lõi Quà Tặng Thêm (Bonus Gift).",
    },
    "DA_Mordekaiser19": {
        "items": ["DA_Bloodthirster", "DA_TitansResolve", "DA_JeweledGauntlet"],
        "alt_items": ["DA_Crownguard", "DA_EdgeOfNight", "DA_GuinsoosRageblade"],
        "avoid_items": [],
        "note": "Chủ lực cận chiến 5 vàng của Pentakill tận dụng tối đa Huyết Kiếm + Quyền Năng Khổng Lồ mới.",
    },
    "DA_Nidalee19": {
        "items": ["DA_JeweledGauntlet", "DA_HandOfJustice", "DA_Morellonomicon"],
        "alt_items": ["DA_VoidStaff", "DA_Bloodthirster", "DA_TitansResolve"],
        "avoid_items": [],
        "note": "Đấu sĩ phép Biên Đạo 5 vàng mạnh về dọn giao tranh giữa và cuối trận.",
    },
    "DA_Nunu19": {
        "items": ["DA_Morellonomicon", "DA_GargoyleStoneplate", "DA_SpiritVisage"],
        "alt_items": ["DA_IonicSpark", "DA_Crownguard", "DA_AdaptiveHelm"],
        "avoid_items": [],
        "note": "Tướng Disco 5 vàng cực hợp Quỷ Thư Morello + đồ Tank hồi phục để lăn cầu đốt cả đội hình địch.",
    },
    "DA_Pyke19": {
        "items": ["DA_InfinityEdge", "DA_HandOfJustice", "DA_EdgeOfNight"],
        "alt_items": ["DA_Bloodthirster", "DA_SteraksGage", "DA_ThiefsGloves"],
        "avoid_items": [],
        "note": "Tướng 5 vàng Rock/Exodia dễ chủ động mở khóa sớm (kể cả để làm cầu nối mở khóa Taliyah).",
    },
    "DA_Rell19": {
        "items": ["DA_GargoyleStoneplate", "DA_ProtectorsVow", "DA_WarmogsArmor"],
        "alt_items": ["DA_Crownguard", "DA_SpiritVisage", "DA_IonicSpark"],
        "avoid_items": [],
        "note": "Top 5 Flex Tank 5 vàng trụ cột bài Exodia / Fast 9; Lời Thề Hộ Vệ giúp tung chiêu khống chế mở giao tranh cực nhanh.",
    },
    "DA_Taliyah19": {
        "items": ["DA_SpearOfShojin", "DA_JeweledGauntlet", "DA_VoidStaff"],
        "alt_items": ["DA_Morellonomicon", "DA_RabadonsDeathcap", "DA_RedBuff"],
        "avoid_items": ["DA_BlueBuff"],
        "note": "Thiếu 5 vàng hãy mở Pyke/Vladimir trước; xếp hàng 2 hoặc 3 nếu ô Beach Pop bị chặn (chiêu thứ 3 tự lướt an toàn).",
    },
    "DA_Teemo19": {
        "items": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_Morellonomicon"],
        "alt_items": ["DA_SpearOfShojin", "DA_RabadonsDeathcap", "DA_StrikersFlail"],
        "avoid_items": [],
        "note": "Chủ lực cuối trận của bài Hyperpop nhận lại bộ đồ phép chuẩn từ Ziggs.",
    },
    "DA_TwistedFate19": {
        "items": ["DA_GuinsoosRageblade", "DA_Morellonomicon", "DA_VoidStaff"],
        "alt_items": ["DA_RabadonsDeathcap", "DA_RedBuff", "DA_JeweledGauntlet"],
        "avoid_items": [],
        "note": "Hack quà hàng chờ: giữ TF trên bench, kéo vào sân khi shop ra 4 hoặc 5 lá giống nhau (nhất là khi có mảnh đồ lẻ) hoặc cần Giảm Hồi Máu gấp.",
    },
    "DA_Vi19": {
        "items": ["DA_Bloodthirster", "DA_SteraksGage", "DA_TitansResolve"],
        "alt_items": ["DA_ThiefsGloves", "DA_InfinityEdge", "DA_Evenshroud"],
        "avoid_items": [],
        "note": "Đấu sĩ 5 vàng EDM / Dũng Sĩ cực lì đòn với Huyết Kiếm + Quyền Năng Khổng Lồ + Móng Vuốt Sterak.",
    },
    "DA_Vladimir19": {
        "items": ["DA_BlueBuff", "DA_Morellonomicon", "DA_JeweledGauntlet"],
        "alt_items": ["DA_VoidStaff", "DA_Bloodthirster", "DA_TitansResolve"],
        "avoid_items": [],
        "note": "Đấu sĩ phép Cổ Điển / Pháp Sư siêu bền; có thể chủ động mở khóa sớm khi cần tướng 5 vàng cho Taliyah.",
    },
    "DA_Zeri19": {
        "items": ["DA_InfinityEdge", "DA_LastWhisper", "DA_StrikersFlail"],
        "alt_items": ["DA_GuinsoosRageblade", "DA_Deathblade", "DA_RedBuff"],
        "avoid_items": ["DA_BlueBuff"],
        "note": "Chủ lực 5 vàng Exodia / Fast 9; đã tự cộng Tốc Đánh / Năng lượng nội tại nên không ưu tiên Bùa Xanh.",
    },
    # --- 7-COST (4) ---
    "DA_BaronNashor19": {
        "items": ["DA_InfinityEdge", "DA_Bloodthirster", "DA_LastWhisper"],
        "alt_items": ["DA_JeweledGauntlet", "DA_TitansResolve", "DA_SteraksGage"],
        "avoid_items": [],
        "note": "Baron (7g) đánh cắp tỷ lệ chí mạng của kẻ địch — ưu tiên tối đa trang bị chí mạng (Vô Cực Kiếm, Găng Bảo Thạch) và Lõi Khảm Bảo Thạch.",
    },
    "DA_Rakan19": {
        "items": ["DA_ProtectorsVow", "DA_Morellonomicon", "DA_VoidStaff"],
        "alt_items": ["DA_Crownguard", "DA_JeweledGauntlet", "DA_HandOfJustice"],
        "avoid_items": [],
        "note": "Tướng 7 vàng khống chế/đột kích mạnh với Lời Thề Hộ Vệ tung chiêu sớm kèm đồ đa dụng đốt & trừ Kháng Phép.",
    },
    "DA_Smeech19": {
        "items": ["DA_Bloodthirster", "DA_SteraksGage", "DA_TitansResolve"],
        "alt_items": ["DA_ThiefsGloves", "DA_InfinityEdge", "DA_HandOfJustice"],
        "avoid_items": [],
        "note": "Chủ lực 7 vàng Exodia / Fast 9: tận dụng Collab / Heartsteel / Illbeats để mở khóa và dùng Búa Rèn / Pandora cuối trận xoay Ấn cho Smeech.",
    },
    "DA_Sona19": {
        "items": ["DA_BlueBuff", "DA_JeweledGauntlet", "DA_RabadonsDeathcap"],
        "alt_items": ["DA_InfinityEdge", "DA_Deathblade", "DA_AdaptiveHelm"],
        "avoid_items": ["DA_SpearOfShojin", "DA_NashorsTooth"],
        "note": "Sona (7g) KHÔNG đánh thường và chuyển toàn bộ SMCK & Tốc Đánh thành SMPT — dùng được gần như mọi đồ sát thương kể cả Vô Cực & Kiếm Tử Thần, TUYỆT ĐỐI TRÁNH Shojin và Nanh Nashor!",
    },
}

_TOP_FLEX_TANK_IDS: frozenset[str] = frozenset(
    e["champion_id"] for e in FLEX_TANKS_RAW["top_flex"]
)
_TRAP_TANK_IDS: frozenset[str] = frozenset(
    e["champion_id"] for e in FLEX_TANKS_RAW["traps"]
)
_SYNERGY_BY_CHAMP: dict[str, dict[str, Any]] = {
    entry["champion_id"]: entry for entry in CHAMPION_ITEM_SYNERGIES_RAW
}


# =============================================================================
# ENTITY RESOLUTION HELPERS
# =============================================================================


def _resolve_item_obj(catalog: KBCatalogProtocol, ref: str) -> Item | None:
    if ref in catalog.items:
        return catalog.items[ref]
    return catalog.resolve_item(ref)


def _resolve_champ_obj(catalog: KBCatalogProtocol, ref: str) -> Champion | None:
    if ref in catalog.champions:
        return catalog.champions[ref]
    return catalog.resolve_champion(ref)


def _resolve_trait_obj(catalog: KBCatalogProtocol, ref: str) -> Trait | None:
    if ref in catalog.traits:
        return catalog.traits[ref]
    return catalog.resolve_trait(ref)


def _resolve_aug_obj(catalog: KBCatalogProtocol, ref: str) -> Any | None:
    augs = getattr(catalog, "augments", None) or {}
    if ref in augs:
        return augs[ref]
    resolver = getattr(catalog, "resolve_augment_obj", None)
    if callable(resolver):
        return resolver(ref)
    return None


def _item_ref_dict(
    catalog: KBCatalogProtocol,
    item_id: str,
    fallback_name: str = "",
) -> dict[str, Any]:
    it = _resolve_item_obj(catalog, item_id)
    if it is not None:
        return {
            "item_id": it.id,
            "item_name": it.name or it.name_vi or it.name_en or fallback_name or it.id,
            "icon_url": it.icon_url,
            "online_icon_url": it.online_icon_url or "",
        }
    return {
        "item_id": item_id,
        "item_name": fallback_name or item_id,
        "icon_url": "",
        "online_icon_url": "",
    }


def _player_item_dict(catalog: KBCatalogProtocol, item_id: str) -> dict[str, Any] | None:
    it = _resolve_item_obj(catalog, item_id)
    if it is None:
        return None
    return {
        "id": it.id,
        "name": it.name or it.name_vi or it.name_en or it.id,
        "icon_url": it.icon_url,
        "online_icon_url": it.online_icon_url or "",
    }


def _build_icons(
    catalog: KBCatalogProtocol,
    *,
    champion_ids: list[str] | None = None,
    item_ids: list[str] | None = None,
    trait_ids: list[str] | None = None,
    augment_ids: list[str] | None = None,
    max_icons: int = 8,
) -> list[dict[str, str]]:
    """Build normalized icon chips strictly from canonical catalog entities."""
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for cid in champion_ids or []:
        ch = _resolve_champ_obj(catalog, cid)
        if ch and ("champion", ch.id) not in seen:
            seen.add(("champion", ch.id))
            out.append(
                {
                    "kind": "champion",
                    "id": ch.id,
                    "name": ch.name or ch.name_vi or ch.name_en or ch.id,
                    "icon_url": ch.icon_url,
                    "online_icon_url": ch.online_icon_url or "",
                }
            )
    for iid in item_ids or []:
        it = _resolve_item_obj(catalog, iid)
        if it and ("item", it.id) not in seen:
            seen.add(("item", it.id))
            out.append(
                {
                    "kind": "item",
                    "id": it.id,
                    "name": it.name or it.name_vi or it.name_en or it.id,
                    "icon_url": it.icon_url,
                    "online_icon_url": it.online_icon_url or "",
                }
            )
    for aid in augment_ids or []:
        aug = _resolve_aug_obj(catalog, aid)
        if aug and ("augment", aug.id) not in seen:
            seen.add(("augment", aug.id))
            out.append(
                {
                    "kind": "augment",
                    "id": aug.id,
                    "name": aug.name or aug.name_vi or aug.name_en or aug.id,
                    "icon_url": aug.icon_url,
                    "online_icon_url": aug.online_icon_url or "",
                }
            )
    for tid in trait_ids or []:
        tr = _resolve_trait_obj(catalog, tid)
        if tr and ("trait", tr.id) not in seen:
            seen.add(("trait", tr.id))
            out.append(
                {
                    "kind": "trait",
                    "id": tr.id,
                    "name": tr.name or tr.name_vi or tr.name_en or tr.id,
                    "icon_url": tr.icon_url,
                    "online_icon_url": tr.online_icon_url or "",
                }
            )
    return out[:max_icons]


def _resolve_id_list(
    catalog: KBCatalogProtocol,
    ids: list[str],
    kind: str,
) -> list[str]:
    out: list[str] = []
    for raw in ids:
        if kind == "champion":
            ent = _resolve_champ_obj(catalog, raw)
            cid = ent.id if ent else raw
        elif kind == "item":
            ent = _resolve_item_obj(catalog, raw)
            cid = ent.id if ent else raw
        elif kind == "trait":
            ent = _resolve_trait_obj(catalog, raw)
            cid = ent.id if ent else raw
        else:
            ent = _resolve_aug_obj(catalog, raw)
            cid = ent.id if ent else raw
        if cid not in out:
            out.append(cid)
    return out


# =============================================================================
# PUBLIC EXPORT PAYLOAD (GET /api/knowledge & web/data/knowledge_base.json)
# =============================================================================


def build_kb_export_payload(catalog: KBCatalogProtocol) -> dict[str, Any]:
    """Build the complete Set 19 Knowledge Base payload with canonical IDs & authentic icons."""
    item_meta_changes: list[dict[str, Any]] = []
    for entry in ITEM_META_CHANGES_RAW:
        base = _item_ref_dict(catalog, entry["item_id"], entry["fallback_name"])
        item_meta_changes.append(
            {
                **base,
                "summary": entry["summary"],
                "verdict": entry["verdict"],
                "role_hint": entry["role_hint"],
            }
        )

    item_tier_list: dict[str, list[dict[str, Any]]] = {}
    for tier in ("S", "A", "B", "C"):
        rows: list[dict[str, Any]] = []
        for entry in ITEM_TIER_LIST_RAW[tier]:
            base = _item_ref_dict(catalog, entry["item_id"], entry["fallback_name"])
            rows.append({**base, "note": entry["note"]})
        item_tier_list[tier] = rows

    item_rules: list[dict[str, Any]] = []
    for rule in ITEM_RULES_RAW:
        item_rules.append(
            {
                "id": rule["id"],
                "title": rule["title"],
                "condition": rule["condition"],
                "action": rule["action"],
                "severity": rule["severity"],
                "champion_ids": _resolve_id_list(catalog, rule["champion_ids"], "champion"),
                "item_ids": _resolve_id_list(catalog, rule["item_ids"], "item"),
                "trait_ids": _resolve_id_list(catalog, rule["trait_ids"], "trait"),
            }
        )

    champion_item_synergies: list[dict[str, Any]] = []
    for syn in CHAMPION_ITEM_SYNERGIES_RAW:
        ch = _resolve_champ_obj(catalog, syn["champion_id"])
        champion_item_synergies.append(
            {
                "champion_id": ch.id if ch else syn["champion_id"],
                "champion_name": ch.name if ch else syn["champion_id"],
                "cost": ch.cost if ch else 1,
                "icon_url": ch.icon_url if ch else "",
                "online_icon_url": ch.online_icon_url if ch else "",
                "mechanic": syn["mechanic"],
                "recommended_items": [
                    _item_ref_dict(catalog, iid) for iid in syn["recommended_item_ids"]
                ],
                "avoid_items": [
                    _item_ref_dict(catalog, iid) for iid in syn["avoid_item_ids"]
                ],
            }
        )

    unlock_rules: list[dict[str, Any]] = []
    for rule in UNLOCK_RULES_RAW:
        raw_cid = rule["champion_id"]
        ch = _resolve_champ_obj(catalog, raw_cid) if raw_cid else None
        unlock_rules.append(
            {
                "id": rule["id"],
                "champion_id": ch.id if ch else raw_cid,
                "champion_name": ch.name if ch else rule["fallback_name"],
                "icon_url": ch.icon_url if ch else "",
                "online_icon_url": ch.online_icon_url if ch else "",
                "title": rule["title"],
                "tip": rule["tip"],
                "related_champion_ids": _resolve_id_list(catalog, rule["related_champion_ids"], "champion"),
                "related_trait_ids": _resolve_id_list(catalog, rule["related_trait_ids"], "trait"),
            }
        )

    tempo_hacks: list[dict[str, Any]] = []
    for hack in TEMPO_HACKS_RAW:
        cids = _resolve_id_list(catalog, hack.get("champion_ids", []), "champion")
        tids = _resolve_id_list(catalog, hack.get("trait_ids", []), "trait")
        aids = _resolve_id_list(catalog, hack.get("augment_ids", []), "augment")
        tempo_hacks.append(
            {
                "id": hack["id"],
                "title": hack["title"],
                "stage": hack["stage"],
                "tip": hack["tip"],
                "champion_ids": cids,
                "trait_ids": tids,
                "icons": _build_icons(
                    catalog, champion_ids=cids, trait_ids=tids, augment_ids=aids, max_icons=6
                ),
            }
        )

    augment_artifact_synergies: list[dict[str, Any]] = []
    for syn in AUGMENT_ARTIFACT_SYNERGIES_RAW:
        aids = _resolve_id_list(catalog, syn["augment_ids"], "augment")
        iids = _resolve_id_list(catalog, syn["item_ids"], "item")
        cids = _resolve_id_list(catalog, syn["champion_ids"], "champion")
        tids = _resolve_id_list(catalog, syn["trait_ids"], "trait")
        augment_artifact_synergies.append(
            {
                "id": syn["id"],
                "kind": syn["kind"],
                "title": syn["title"],
                "tip": syn["tip"],
                "augment_ids": aids,
                "item_ids": iids,
                "champion_ids": cids,
                "trait_ids": tids,
                "icons": _build_icons(
                    catalog,
                    augment_ids=aids[:2],
                    item_ids=iids[:3],
                    champion_ids=cids[:3],
                    trait_ids=tids[:2],
                    max_icons=6,
                ),
            }
        )

    comp_archetypes: list[dict[str, Any]] = []
    for arch in COMP_ARCHETYPES_RAW:
        cids = _resolve_id_list(catalog, arch["key_champion_ids"], "champion")
        tids = _resolve_id_list(catalog, arch["key_trait_ids"], "trait")
        comp_archetypes.append(
            {
                "id": arch["id"],
                "name": arch["name"],
                "keywords": list(arch["keywords"]),
                "key_champion_ids": cids,
                "key_trait_ids": tids,
                "carries_and_tanks": arch["carries_and_tanks"],
                "strategy": arch["strategy"],
                "win_condition": arch["win_condition"],
                "icons": _build_icons(
                    catalog, champion_ids=cids[:5], trait_ids=tids[:2], max_icons=7
                ),
            }
        )

    def _build_tank_entries(raw_list: list[dict[str, str]]) -> list[dict[str, Any]]:
        out = []
        for entry in raw_list:
            ch = _resolve_champ_obj(catalog, entry["champion_id"])
            out.append(
                {
                    "champion_id": ch.id if ch else entry["champion_id"],
                    "champion_name": ch.name if ch else entry["champion_id"],
                    "cost": ch.cost if ch else 4,
                    "icon_url": ch.icon_url if ch else "",
                    "online_icon_url": ch.online_icon_url if ch else "",
                    "note": entry["note"],
                }
            )
        return out

    flex_tanks = {
        "top_flex": _build_tank_entries(FLEX_TANKS_RAW["top_flex"]),
        "traps": _build_tank_entries(FLEX_TANKS_RAW["traps"]),
    }

    positioning_rules: list[dict[str, Any]] = []
    for rule in POSITIONING_RULES_RAW:
        cids = _resolve_id_list(catalog, rule["champion_ids"], "champion")
        tids = _resolve_id_list(catalog, rule["trait_ids"], "trait")
        positioning_rules.append(
            {
                "id": rule["id"],
                "scope": rule["scope"],
                "champion_ids": cids,
                "trait_ids": tids,
                "hex_hint": rule["hex_hint"],
                "title": rule["title"],
                "tip": rule["tip"],
                "icons": _build_icons(
                    catalog, champion_ids=cids[:4], trait_ids=tids[:2], max_icons=5
                ),
            }
        )

    counter_positioning: list[dict[str, Any]] = []
    for rule in COUNTER_POSITIONING_RAW:
        cids = _resolve_id_list(catalog, rule["champion_ids"], "champion")
        tids = _resolve_id_list(catalog, rule["trait_ids"], "trait")
        counter_positioning.append(
            {
                "id": rule["id"],
                "against": rule["against"],
                "champion_ids": cids,
                "trait_ids": tids,
                "tip": rule["tip"],
                "icons": _build_icons(
                    catalog, champion_ids=cids[:4], trait_ids=tids[:2], max_icons=5
                ),
            }
        )

    champion_bis: dict[str, dict[str, Any]] = {}
    for raw_cid, spec in CHAMPION_BIS_RAW.items():
        ch = _resolve_champ_obj(catalog, raw_cid)
        cid = ch.id if ch else raw_cid
        champion_bis[cid] = {
            "champion_id": cid,
            "champion_name": ch.name if ch else raw_cid,
            "cost": ch.cost if ch else 1,
            "role": ch.role if ch else "carry",
            "icon_url": ch.icon_url if ch else "",
            "online_icon_url": ch.online_icon_url if ch else "",
            "items": [_item_ref_dict(catalog, iid) for iid in spec["items"]],
            "alt_items": [_item_ref_dict(catalog, iid) for iid in spec["alt_items"]],
            "avoid_items": [_item_ref_dict(catalog, iid) for iid in spec["avoid_items"]],
            "note": spec["note"],
        }

    return {
        "set": getattr(catalog, "set", SET_NUMBER) or SET_NUMBER,
        "set_name_vi": SET_NAME_VI,
        "patch": getattr(catalog, "patch", "") or "19.2",
        "item_meta_changes": item_meta_changes,
        "item_tier_list": item_tier_list,
        "item_rules": item_rules,
        "champion_item_synergies": champion_item_synergies,
        "unlock_rules": unlock_rules,
        "tempo_hacks": tempo_hacks,
        "augment_artifact_synergies": augment_artifact_synergies,
        "comp_archetypes": comp_archetypes,
        "flex_tanks": flex_tanks,
        "positioning_rules": positioning_rules,
        "counter_positioning": counter_positioning,
        "champion_bis": champion_bis,
    }


def get_champion_bis_for_player(
    champion_id: str,
    catalog: KBCatalogProtocol,
) -> dict[str, Any] | None:
    """Return Section 5 BiS items, avoid items, and note formatted for top_carry_bis."""
    ch = _resolve_champ_obj(catalog, champion_id)
    cid = ch.id if ch else champion_id
    spec = CHAMPION_BIS_RAW.get(cid)
    if spec is None:
        return None
    kb_bis_items = [
        obj for iid in spec["items"] if (obj := _player_item_dict(catalog, iid)) is not None
    ]
    kb_avoid_items = [
        obj for iid in spec["avoid_items"] if (obj := _player_item_dict(catalog, iid)) is not None
    ]
    return {
        "kb_bis_items": kb_bis_items,
        "kb_avoid_items": kb_avoid_items,
        "kb_note": spec["note"],
    }


# =============================================================================
# PLAYER MATCH ANALYZER (app/player.py -> flex_profile["kb_insights"] & tips)
# =============================================================================


def _match_archetypes_for_entities(
    champ_ids: set[str],
    trait_ids: set[str],
    comp_names: list[str],
) -> list[dict[str, Any]]:
    scored: list[tuple[int, dict[str, Any]]] = []
    joined_names = " ".join(n.lower() for n in comp_names)
    for arch in COMP_ARCHETYPES_RAW:
        score = 0
        c_hits = len(champ_ids & set(arch["key_champion_ids"]))
        t_hits = len(trait_ids & set(arch["key_trait_ids"]))
        score += c_hits * 3 + t_hits * 4
        if any(kw in joined_names for kw in arch["keywords"]):
            score += 4
        if score >= 5:
            scored.append((score, arch))
    scored.sort(key=lambda pair: -pair[0])
    return [arch for _, arch in scored]


def _build_tank_entry(catalog: KBCatalogProtocol, raw: dict[str, str]) -> dict[str, Any]:
    ch = _resolve_champ_obj(catalog, raw["champion_id"])
    return {
        "champion_id": ch.id if ch else raw["champion_id"],
        "champion_name": ch.name if ch else raw["champion_id"],
        "cost": ch.cost if ch else 4,
        "icon_url": ch.icon_url if ch else "",
        "online_icon_url": ch.online_icon_url if ch else "",
        "note": raw["note"],
    }


def analyze_player_with_kb(
    resolved_matches: list[PlayerMatch],
    most_played: dict[str, list[MostPlayedEntry]],
    top_carry: MostPlayedEntry | None,
    comp_freq: Counter[str],
    comps: list[Comp],
    catalog: KBCatalogProtocol,
) -> dict[str, Any]:
    """Analyze a player's Set 19 matches against the full Knowledge Base."""
    total_games = len(resolved_matches)
    top_flex_list = [_build_tank_entry(catalog, e) for e in FLEX_TANKS_RAW["top_flex"]]
    traps_list = [_build_tank_entry(catalog, e) for e in FLEX_TANKS_RAW["traps"]]
    all_counters = [
        {
            "id": rule["id"],
            "against": rule["against"],
            "tip": rule["tip"],
            "champion_ids": _resolve_id_list(catalog, rule["champion_ids"], "champion"),
            "icons": _build_icons(
                catalog,
                champion_ids=rule["champion_ids"][:4],
                trait_ids=rule["trait_ids"][:2],
                max_icons=5,
            ),
        }
        for rule in COUNTER_POSITIONING_RAW
    ]

    # --- 0-GAME / STARTER MODE ---
    if total_games == 0:
        starter_champs = [
            "DA_19_Ahri",
            "DA_Ekko19",
            "DA_Zeri19",
            "DA_Alistar19",
            "DA_Sona19",
            "DA_Amumu19",
        ]
        starter_bis_guides: list[dict[str, Any]] = []
        for cid in starter_champs:
            ch = _resolve_champ_obj(catalog, cid)
            spec = CHAMPION_BIS_RAW.get(cid)
            if not spec:
                continue
            syn = _SYNERGY_BY_CHAMP.get(cid)
            starter_bis_guides.append(
                {
                    "champion_id": ch.id if ch else cid,
                    "champion_name": ch.name if ch else cid,
                    "cost": ch.cost if ch else 4,
                    "role": ch.role if ch else "carry",
                    "icon_url": ch.icon_url if ch else "",
                    "online_icon_url": ch.online_icon_url if ch else "",
                    "games": 0,
                    "avg_placement": None,
                    "items": [_item_ref_dict(catalog, iid) for iid in spec["items"]],
                    "alt_items": [_item_ref_dict(catalog, iid) for iid in spec["alt_items"][:3]],
                    "avoid_items": [_item_ref_dict(catalog, iid) for iid in spec["avoid_items"]],
                    "note": spec["note"],
                    "mechanic": syn["mechanic"] if syn else "",
                }
            )

        starter_pos_ids = {"pos_alistar", "pos_locke", "pos_janna", "pos_ksante", "pos_wukong", "pos_trickshot_bounce"}
        starter_pos = [
            {
                "id": r["id"],
                "hex_hint": r["hex_hint"],
                "title": r["title"],
                "tip": r["tip"],
                "champion_ids": _resolve_id_list(catalog, r["champion_ids"], "champion"),
                "icons": _build_icons(
                    catalog, champion_ids=r["champion_ids"][:3], trait_ids=r["trait_ids"][:2], max_icons=5
                ),
            }
            for r in POSITIONING_RULES_RAW
            if r["id"] in starter_pos_ids
        ]

        starter_tempo = [
            {
                "id": UNLOCK_RULES_RAW[0]["id"],
                "kind": "unlock",
                "title": UNLOCK_RULES_RAW[0]["title"],
                "stage": "Stage 2–3",
                "tip": UNLOCK_RULES_RAW[0]["tip"],
                "icons": [],
            },
            {
                "id": UNLOCK_RULES_RAW[1]["id"],
                "kind": "unlock",
                "title": UNLOCK_RULES_RAW[1]["title"],
                "stage": "Stage 2–3",
                "tip": UNLOCK_RULES_RAW[1]["tip"],
                "icons": _build_icons(catalog, champion_ids=["DA_Samira19", "DA_Evelynn19", "DA_Vayne19"], max_icons=4),
            },
            {
                "id": UNLOCK_RULES_RAW[3]["id"],
                "kind": "unlock",
                "title": UNLOCK_RULES_RAW[3]["title"],
                "stage": "Stage 3–4",
                "tip": UNLOCK_RULES_RAW[3]["tip"],
                "icons": _build_icons(catalog, champion_ids=["DA_Alistar19", "DA_Gnar19", "DA_Jhin19"], max_icons=4),
            },
            {
                "id": TEMPO_HACKS_RAW[2]["id"],
                "kind": "tempo",
                "title": TEMPO_HACKS_RAW[2]["title"],
                "stage": TEMPO_HACKS_RAW[2]["stage"],
                "tip": TEMPO_HACKS_RAW[2]["tip"],
                "icons": _build_icons(catalog, champion_ids=["DA_Kennen19"], max_icons=3),
            },
            {
                "id": TEMPO_HACKS_RAW[3]["id"],
                "kind": "tempo",
                "title": TEMPO_HACKS_RAW[3]["title"],
                "stage": TEMPO_HACKS_RAW[3]["stage"],
                "tip": TEMPO_HACKS_RAW[3]["tip"],
                "icons": _build_icons(catalog, champion_ids=["DA_Seraphine19_Indie"], max_icons=3),
            },
        ]

        return {
            "summary": (
                "Chưa có lịch sử trận Mùa 19 — áp dụng ngay quy tắc slam đồ hạng S "
                "(Quỷ Thư Morello, Vương Miện Hoàng Gia, Thú Tượng Thạch Giáp, Bùa Xanh), "
                "Top 5 Tank Flex và mẹo xếp góc chuẩn dưới đây để leo rank ổn định."
            ),
            "item_audit": {
                "s_tier_count": 0,
                "a_tier_count": 0,
                "b_tier_count": 0,
                "c_tier_count": 0,
                "anti_heal_games": 0,
                "total_games": 0,
                "warnings": [],
                "highlights": [
                    {
                        "severity": "info",
                        "title": "Ưu tiên slam đồ hạng S giữ thế Flex từ Stage 2",
                        "detail": "Quỷ Thư Morello, Thú Tượng Thạch Giáp, Vương Miện Hoàng Gia (+25% hồi máu/khiên), Giáp Tâm Linh và Bùa Xanh đang thống trị meta Mùa 19.",
                        "icons": _build_icons(
                            catalog,
                            item_ids=[
                                "DA_Morellonomicon",
                                "DA_GargoyleStoneplate",
                                "DA_Crownguard",
                                "DA_SpiritVisage",
                                "DA_BlueBuff",
                            ],
                            max_icons=5,
                        ),
                    },
                    {
                        "severity": "info",
                        "title": "Nắm rõ 2 cơ chế bắt buộc: Sona & Đồ Tể",
                        "detail": "Sona (7g) không đánh thường nên tránh Shojin & Nanh Nashor; tướng Đồ Tể đã tự cộng Tốc Đánh nên tránh slam sớm Cuồng Đao/Bùa Đỏ.",
                        "icons": _build_icons(
                            catalog,
                            champion_ids=["DA_Sona19"],
                            trait_ids=["DA_Mosher19"],
                            item_ids=["DA_SpearOfShojin", "DA_NashorsTooth"],
                            max_icons=4,
                        ),
                    },
                ],
            },
            "champion_bis_guides": starter_bis_guides,
            "positioning_checklist": starter_pos,
            "counter_positioning": all_counters,
            "tempo_and_unlock_tips": starter_tempo,
            "flex_tank_notes": {
                "top_flex": top_flex_list,
                "traps": traps_list,
                "detected_traps": [],
            },
        }

    # --- MULTI-MATCH REAL ANALYSIS ---
    tier_counts: Counter[str] = Counter()
    c_tier_built: Counter[str] = Counter()
    anti_heal_games = 0
    sona_bad_items_games = 0
    sona_bad_items_seen: list[str] = []
    slayer_as_trap_games = 0
    slayer_as_units: list[str] = []
    karthus_mana_games = 0
    qiyana_ie_games = 0
    shyvana_solo_tank_games = 0
    mundo_solo_tank_games = 0
    smart_synergy_hits: list[tuple[str, str, list[str], list[str]]] = []

    played_champ_ids: set[str] = set()
    played_trait_ids: set[str] = set()
    played_augment_ids: set[str] = set()
    champ_perf_map: dict[str, list[int]] = {}

    for match in resolved_matches:
        has_anti_heal = False
        match_tank_units_with_items: list[tuple[str, int]] = []
        match_slayer_trap = False
        match_sona_bad = False

        for tr in match.traits:
            if tr.id:
                played_trait_ids.add(tr.id)
        for aid in match.augment_ids:
            if aid:
                played_augment_ids.add(aid)

        for unit in match.units:
            ch = _resolve_champ_obj(catalog, unit.id)
            cid = ch.id if ch else unit.id
            played_champ_ids.add(cid)
            champ_perf_map.setdefault(cid, []).append(match.placement)

            unit_item_ids: list[str] = []
            tank_item_cnt = 0
            for raw_it in unit.items:
                it = _resolve_item_obj(catalog, raw_it)
                iid = it.id if it else raw_it
                unit_item_ids.append(iid)
                tier = ITEM_TIER_MAP.get(iid)
                if tier:
                    tier_counts[tier] += 1
                    if tier == "C":
                        c_tier_built[iid] += 1
                if iid in ANTI_HEAL_ITEM_IDS:
                    has_anti_heal = True
                if iid in TANK_ITEM_IDS:
                    tank_item_cnt += 1

            if tank_item_cnt >= 1:
                match_tank_units_with_items.append((cid, tank_item_cnt))

            # Pattern 1: Sona + Shojin/Nashor
            if cid == "DA_Sona19":
                bad = [iid for iid in unit_item_ids if iid in SONA_AVOID_ITEMS]
                if bad:
                    match_sona_bad = True
                    sona_bad_items_seen.extend(bad)

            # Pattern 2: Slayer (DA_Mosher19) + Guinsoo/RedBuff
            unit_traits = set(ch.traits) if ch else set()
            if "DA_Mosher19" in unit_traits and any(iid in SLAYER_EARLY_TRAP_ITEMS for iid in unit_item_ids):
                match_slayer_trap = True
                if cid not in slayer_as_units:
                    slayer_as_units.append(cid)

            # Pattern 3: Karthus + Shojin/BlueBuff
            if cid == "DA_Karthus19" and any(iid in KARTHUS_AVOID_ITEMS for iid in unit_item_ids):
                karthus_mana_games += 1

            # Pattern 4: Qiyana + IE without Deathblade
            if cid == "DA_Qiyana19" and "DA_InfinityEdge" in unit_item_ids and "DA_Deathblade" not in unit_item_ids:
                qiyana_ie_games += 1

            # Positive hidden synergy detection
            if cid == "DA_Lulu19" and any(iid in (ANTI_HEAL_ITEM_IDS | SHRED_SUNDER_ITEM_IDS) for iid in unit_item_ids):
                smart_synergy_hits.append(
                    (
                        "Tận dụng tốt cơ chế ẩn của Lulu",
                        "Bạn đã lắp đồ đa dụng/debuff cho Lulu để truyền hiệu ứng qua kỹ năng buff.",
                        ["DA_Lulu19"],
                        [iid for iid in unit_item_ids if iid in (ANTI_HEAL_ITEM_IDS | SHRED_SUNDER_ITEM_IDS)][:2],
                    )
                )
            elif cid == "DA_Graves19" and any(
                iid in {"DA_Artifact_HellfireHatchet", "DA_Artifact_TitanicHydra", "DA_Artifact_WitsEnd", "DA_Swiftstriker19_Emblem"}
                for iid in unit_item_ids
            ):
                smart_synergy_hits.append(
                    (
                        "Tối ưu 5 viên đạn on-hit trên Graves",
                        "Bạn khai thác chuẩn combo đòn đánh on-hit trên Graves — cực kỳ hiệu quả ở Mùa 19.",
                        ["DA_Graves19"],
                        unit_item_ids[:2],
                    )
                )
            elif cid == "DA_BaronNashor19" and any(iid in CRIT_ITEM_IDS for iid in unit_item_ids):
                smart_synergy_hits.append(
                    (
                        "Chuẩn hóa đồ Chí Mạng cho Baron Nashor",
                        "Baron đánh cắp tỷ lệ chí mạng địch — bạn lên đúng trang bị chí mạng để tối đa sát thương.",
                        ["DA_BaronNashor19"],
                        [iid for iid in unit_item_ids if iid in CRIT_ITEM_IDS][:2],
                    )
                )
            elif cid == "DA_Senna19" and sum(1 for iid in unit_item_ids if iid in MANA_REGEN_ITEM_IDS) >= 2:
                smart_synergy_hits.append(
                    (
                        "Combo Senna 2 món hồi năng lượng chuẩn bài",
                        "Senna tung chiêu liên hoàn mà không cần đánh thường nhờ 2 món hồi năng lượng.",
                        ["DA_Senna19"],
                        [iid for iid in unit_item_ids if iid in MANA_REGEN_ITEM_IDS][:2],
                    )
                )

        if has_anti_heal:
            anti_heal_games += 1
        if match_sona_bad:
            sona_bad_items_games += 1
        if match_slayer_trap:
            slayer_as_trap_games += 1

        # Tank trap detection (Shyvana / Dr. Mundo as primary/solo tank)
        for trap_cid, t_cnt in match_tank_units_with_items:
            if t_cnt >= 2:
                other_main_tanks = [
                    ocid for ocid, ocnt in match_tank_units_with_items if ocid != trap_cid and ocnt >= 2
                ]
                if trap_cid == "DA_Shyvana19" and not other_main_tanks:
                    shyvana_solo_tank_games += 1
                elif trap_cid == "DA_DrMundo19" and not other_main_tanks and match.placement >= 5:
                    mundo_solo_tank_games += 1

    s_cnt = tier_counts["S"]
    a_cnt = tier_counts["A"]
    b_cnt = tier_counts["B"]
    c_cnt = tier_counts["C"]
    total_tiered = s_cnt + a_cnt + b_cnt + c_cnt

    warnings: list[dict[str, Any]] = []
    highlights: list[dict[str, Any]] = []

    if sona_bad_items_games > 0:
        bad_unique = list(dict.fromkeys(sona_bad_items_seen))
        bad_names = ", ".join(
            (_resolve_item_obj(catalog, iid).name if _resolve_item_obj(catalog, iid) else iid)
            for iid in bad_unique
        )
        warnings.append(
            {
                "severity": "critical",
                "title": f"Lắp {bad_names} trên Sona ({sona_bad_items_games} trận)",
                "detail": "Sona (7g) KHÔNG đánh thường và tự chuyển SMCK/Tốc Đánh sang SMPT — tuyệt đối tránh Ngọn Giáo Shojin và Nanh Nashor; hãy đổi sang Bùa Xanh, Găng Bảo Thạch, Vô Cực Kiếm hoặc Kiếm Tử Thần.",
                "icons": _build_icons(
                    catalog,
                    champion_ids=["DA_Sona19"],
                    item_ids=bad_unique + ["DA_BlueBuff"],
                    max_icons=4,
                ),
            }
        )

    anti_heal_rate = (anti_heal_games / total_games) if total_games > 0 else 0.0
    if total_games >= 2 and anti_heal_rate < 0.5:
        warnings.append(
            {
                "severity": "warning",
                "title": f"Thiếu Giảm Hồi Máu trong meta Tank hồi phục ({anti_heal_games}/{total_games} trận)",
                "detail": "Vương Miện Hoàng Gia (+25% hiệu lực hồi máu/lá chắn) và Giáp Tâm Linh đang rất mạnh — hãy ưu tiên slam sớm Quỷ Thư Morello, Bùa Đỏ hoặc Áo Choàng Lửa.",
                "icons": _build_icons(
                    catalog,
                    item_ids=["DA_Morellonomicon", "DA_RedBuff", "DA_SunfireCape"],
                    max_icons=3,
                ),
            }
        )
    elif total_games >= 2 and anti_heal_rate >= 0.6:
        highlights.append(
            {
                "severity": "strength",
                "title": f"Kỷ luật Giảm Hồi Máu tốt ({anti_heal_games}/{total_games} trận)",
                "detail": "Bạn duy trì đều Quỷ Thư Morello / Bùa Đỏ / Áo Choàng Lửa để khắc chế các tuyến trước hồi phục mạnh ở Mùa 19.",
                "icons": _build_icons(
                    catalog, item_ids=["DA_Morellonomicon", "DA_RedBuff"], max_icons=3
                ),
            }
        )

    if slayer_as_trap_games > 0:
        warnings.append(
            {
                "severity": "warning",
                "title": f"Bẫy ghép đồ Tốc Đánh cho Đồ Tể ({slayer_as_trap_games} trận)",
                "detail": "Tộc Đồ Tể đã cộng sẵn rất nhiều Tốc Đánh — Cuồng Đao Guinsoo & Bùa Đỏ kém tối ưu hơn Huyết Kiếm (+35% hút máu) và Quyền Năng Khổng Lồ (+15% máu & miễn nhiễm CC).",
                "icons": _build_icons(
                    catalog,
                    trait_ids=["DA_Mosher19"],
                    champion_ids=slayer_as_units[:2],
                    item_ids=["DA_GuinsoosRageblade", "DA_Bloodthirster", "DA_TitansResolve"],
                    max_icons=5,
                ),
            }
        )

    if total_tiered >= 6 and (c_cnt / total_tiered) >= 0.22:
        top_c_ids = [iid for iid, _ in c_tier_built.most_common(3)]
        top_c_names = ", ".join(
            (_resolve_item_obj(catalog, iid).name if _resolve_item_obj(catalog, iid) else iid)
            for iid in top_c_ids
        )
        warnings.append(
            {
                "severity": "warning",
                "title": f"Dùng nhiều trang bị hạng C ({c_cnt}/{total_tiered} món — {round(c_cnt / total_tiered * 100)}%)",
                "detail": f"Các món hạng C hay xuất hiện ({top_c_names}) kém ổn định ở Mùa 19; hãy ưu tiên chuyển mảnh sang hạng S/A như Bùa Xanh, Quỷ Thư Morello, Vương Miện Hoàng Gia, Giáp Tâm Linh hoặc Chùy Đoản Côn.",
                "icons": _build_icons(catalog, item_ids=top_c_ids, max_icons=4),
            }
        )
    elif total_tiered >= 6 and ((s_cnt + a_cnt) / total_tiered) >= 0.62:
        sa_pct = round((s_cnt + a_cnt) / total_tiered * 100)
        highlights.append(
            {
                "severity": "strength",
                "title": f"Ưu tiên trang bị Meta S/A rất chuẩn ({sa_pct}%)",
                "detail": f"Có tới {s_cnt} món hạng S và {a_cnt} món hạng A trên tổng {total_tiered} trang bị hoàn chỉnh — tối ưu hóa tốt sức mạnh bàn cờ Mùa 19.",
                "icons": _build_icons(
                    catalog,
                    item_ids=["DA_GargoyleStoneplate", "DA_Crownguard", "DA_Morellonomicon", "DA_BlueBuff"],
                    max_icons=4,
                ),
            }
        )

    if karthus_mana_games > 0:
        warnings.append(
            {
                "severity": "warning",
                "title": f"Karthus ghép Shojin/Bùa Xanh thay vì SMPT thuần ({karthus_mana_games} trận)",
                "detail": "Karthus mạnh nhất với bộ SMPT bùng nổ (Găng Bảo Thạch, Mũ Phù Thủy, Chùy Đoản Côn) thay vì trang bị hồi năng lượng.",
                "icons": _build_icons(
                    catalog,
                    champion_ids=["DA_Karthus19"],
                    item_ids=["DA_JeweledGauntlet", "DA_RabadonsDeathcap", "DA_StrikersFlail"],
                    max_icons=4,
                ),
            }
        )

    if qiyana_ie_games > 0:
        warnings.append(
            {
                "severity": "warning",
                "title": f"Qiyana ưu tiên Kiếm Tử Thần hơn Vô Cực Kiếm ({qiyana_ie_games} trận)",
                "detail": "Ở Mùa 19, Kiếm Tử Thần cho hiệu quả sát thương tốt hơn Vô Cực Kiếm trên Qiyana.",
                "icons": _build_icons(
                    catalog,
                    champion_ids=["DA_Qiyana19"],
                    item_ids=["DA_Deathblade", "DA_InfinityEdge"],
                    max_icons=3,
                ),
            }
        )

    detected_traps: list[dict[str, Any]] = []
    if shyvana_solo_tank_games > 0:
        sh_entry = _build_tank_entry(catalog, FLEX_TANKS_RAW["traps"][0])
        sh_entry["games"] = shyvana_solo_tank_games
        detected_traps.append(sh_entry)
        warnings.append(
            {
                "severity": "warning",
                "title": f"Bẫy Solo Tank Shyvana ({shyvana_solo_tank_games} trận)",
                "detail": "Shyvana thiên sát thương nên rất mỏng nếu gánh tuyến trước một mình — hãy kẹp thêm Amumu, K'Sante, Garen, Alistar hoặc Tibbers cầm đồ Tank chính.",
                "icons": _build_icons(
                    catalog,
                    champion_ids=["DA_Shyvana19", "DA_Amumu19", "DA_Alistar19"],
                    max_icons=3,
                ),
            }
        )
    if mundo_solo_tank_games > 0:
        md_entry = _build_tank_entry(catalog, FLEX_TANKS_RAW["traps"][1])
        md_entry["games"] = mundo_solo_tank_games
        detected_traps.append(md_entry)
        warnings.append(
            {
                "severity": "warning",
                "title": f"Lưu ý Dr. Mundo chưa kịp tích máu ({mundo_solo_tank_games} trận out-top)",
                "detail": "Dr. Mundo rất yếu 1–2 vòng đầu khi chưa tích đủ Máu: hãy xếp giữa hàng 1 tích máu trước rồi mới chuyển bộ đồ Tank chính sang.",
                "icons": _build_icons(catalog, champion_ids=["DA_DrMundo19", "DA_Rell19"], max_icons=3),
            }
        )

    seen_syn_titles: set[str] = set()
    for title, detail, cids, iids in smart_synergy_hits:
        if title in seen_syn_titles:
            continue
        seen_syn_titles.add(title)
        highlights.append(
            {
                "severity": "strength",
                "title": title,
                "detail": detail,
                "icons": _build_icons(catalog, champion_ids=cids, item_ids=iids, max_icons=4),
            }
        )

    # --- Champion BiS Guides for player's top units ---
    candidate_cids: list[str] = []
    if top_carry is not None:
        ch_tc = _resolve_champ_obj(catalog, top_carry.id)
        candidate_cids.append(ch_tc.id if ch_tc else top_carry.id)
    for mp in most_played.get("champions") or []:
        ch_mp = _resolve_champ_obj(catalog, mp.id)
        cid = ch_mp.id if ch_mp else mp.id
        if cid not in candidate_cids:
            candidate_cids.append(cid)

    mp_lookup = {mp.id: mp for mp in (most_played.get("champions") or [])}
    champion_bis_guides: list[dict[str, Any]] = []
    for cid in candidate_cids[:6]:
        spec = CHAMPION_BIS_RAW.get(cid)
        if not spec:
            continue
        ch = _resolve_champ_obj(catalog, cid)
        syn = _SYNERGY_BY_CHAMP.get(cid)
        places = champ_perf_map.get(cid, [])
        mp_entry = mp_lookup.get(cid)
        g_cnt = mp_entry.games if mp_entry else len(places)
        avg_pl = (
            mp_entry.avg_placement
            if mp_entry
            else (round(sum(places) / len(places), 2) if places else None)
        )
        champion_bis_guides.append(
            {
                "champion_id": ch.id if ch else cid,
                "champion_name": ch.name if ch else cid,
                "cost": ch.cost if ch else 1,
                "role": ch.role if ch else "carry",
                "icon_url": ch.icon_url if ch else "",
                "online_icon_url": ch.online_icon_url if ch else "",
                "games": g_cnt,
                "avg_placement": avg_pl,
                "items": [_item_ref_dict(catalog, iid) for iid in spec["items"]],
                "alt_items": [_item_ref_dict(catalog, iid) for iid in spec["alt_items"][:3]],
                "avoid_items": [_item_ref_dict(catalog, iid) for iid in spec["avoid_items"]],
                "note": spec["note"],
                "mechanic": syn["mechanic"] if syn else "",
            }
        )

    # --- Positioning Checklist tailored to played champions & traits ---
    positioning_checklist: list[dict[str, Any]] = []
    seen_pos: set[str] = set()
    for rule in POSITIONING_RULES_RAW:
        if (played_champ_ids & set(rule["champion_ids"])) or (played_trait_ids & set(rule["trait_ids"])):
            seen_pos.add(rule["id"])
            positioning_checklist.append(
                {
                    "id": rule["id"],
                    "hex_hint": rule["hex_hint"],
                    "title": rule["title"],
                    "tip": rule["tip"],
                    "champion_ids": _resolve_id_list(catalog, rule["champion_ids"], "champion"),
                    "icons": _build_icons(
                        catalog,
                        champion_ids=rule["champion_ids"][:4],
                        trait_ids=rule["trait_ids"][:2],
                        max_icons=5,
                    ),
                }
            )
        if len(positioning_checklist) >= 7:
            break
    if len(positioning_checklist) < 3:
        for fallback_id in ("pos_alistar", "pos_locke", "pos_janna", "pos_ksante"):
            if fallback_id in seen_pos:
                continue
            rule = next((r for r in POSITIONING_RULES_RAW if r["id"] == fallback_id), None)
            if rule:
                positioning_checklist.append(
                    {
                        "id": rule["id"],
                        "hex_hint": rule["hex_hint"],
                        "title": rule["title"],
                        "tip": rule["tip"],
                        "champion_ids": _resolve_id_list(catalog, rule["champion_ids"], "champion"),
                        "icons": _build_icons(
                            catalog,
                            champion_ids=rule["champion_ids"][:4],
                            trait_ids=rule["trait_ids"][:2],
                            max_icons=5,
                        ),
                    }
                )
            if len(positioning_checklist) >= 4:
                break

    # --- Tempo, Unlock & Augment/Artifact Tips tailored to played units/traits ---
    tempo_and_unlock_tips: list[dict[str, Any]] = []
    seen_tip_ids: set[str] = set()

    for rule in UNLOCK_RULES_RAW:
        rel_c = set(rule["related_champion_ids"])
        if rule["champion_id"]:
            rel_c.add(rule["champion_id"])
        rel_t = set(rule["related_trait_ids"])
        if (played_champ_ids & rel_c) or (played_trait_ids & rel_t):
            seen_tip_ids.add(rule["id"])
            tempo_and_unlock_tips.append(
                {
                    "id": rule["id"],
                    "kind": "unlock",
                    "title": rule["title"],
                    "stage": "Mở Khóa",
                    "tip": rule["tip"],
                    "icons": _build_icons(
                        catalog,
                        champion_ids=([rule["champion_id"]] if rule["champion_id"] else [])
                        + rule["related_champion_ids"][:2],
                        trait_ids=rule["related_trait_ids"][:2],
                        max_icons=4,
                    ),
                }
            )

    for hack in TEMPO_HACKS_RAW:
        if (played_champ_ids & set(hack.get("champion_ids", []))) or (
            played_trait_ids & set(hack.get("trait_ids", []))
        ) or (played_augment_ids & set(hack.get("augment_ids", []))):
            seen_tip_ids.add(hack["id"])
            tempo_and_unlock_tips.append(
                {
                    "id": hack["id"],
                    "kind": "tempo",
                    "title": hack["title"],
                    "stage": hack["stage"],
                    "tip": hack["tip"],
                    "icons": _build_icons(
                        catalog,
                        champion_ids=hack.get("champion_ids", [])[:3],
                        trait_ids=hack.get("trait_ids", [])[:2],
                        augment_ids=hack.get("augment_ids", [])[:2],
                        max_icons=5,
                    ),
                }
            )

    for syn in AUGMENT_ARTIFACT_SYNERGIES_RAW:
        if (
            (played_champ_ids & set(syn["champion_ids"]))
            or (played_trait_ids & set(syn["trait_ids"]))
            or (played_augment_ids & set(syn["augment_ids"]))
        ):
            if syn["id"] in seen_tip_ids:
                continue
            seen_tip_ids.add(syn["id"])
            tempo_and_unlock_tips.append(
                {
                    "id": syn["id"],
                    "kind": syn["kind"],
                    "title": syn["title"],
                    "stage": "Lõi / Tạo Tác",
                    "tip": syn["tip"],
                    "icons": _build_icons(
                        catalog,
                        augment_ids=syn["augment_ids"][:2],
                        item_ids=syn["item_ids"][:2],
                        champion_ids=syn["champion_ids"][:2],
                        max_icons=5,
                    ),
                }
            )

    # Guarantee at least 4 high-impact Set 19 tips
    if len(tempo_and_unlock_tips) < 4:
        for fallback in (
            {
                "id": UNLOCK_RULES_RAW[0]["id"],
                "kind": "unlock",
                "title": UNLOCK_RULES_RAW[0]["title"],
                "stage": "Mở Khóa",
                "tip": UNLOCK_RULES_RAW[0]["tip"],
                "icons": [],
            },
            {
                "id": TEMPO_HACKS_RAW[0]["id"],
                "kind": "tempo",
                "title": TEMPO_HACKS_RAW[0]["title"],
                "stage": TEMPO_HACKS_RAW[0]["stage"],
                "tip": TEMPO_HACKS_RAW[0]["tip"],
                "icons": _build_icons(catalog, champion_ids=["DA_MissFortune19"], max_icons=2),
            },
            {
                "id": TEMPO_HACKS_RAW[2]["id"],
                "kind": "tempo",
                "title": TEMPO_HACKS_RAW[2]["title"],
                "stage": TEMPO_HACKS_RAW[2]["stage"],
                "tip": TEMPO_HACKS_RAW[2]["tip"],
                "icons": _build_icons(catalog, champion_ids=["DA_Kennen19"], max_icons=2),
            },
            {
                "id": TEMPO_HACKS_RAW[4]["id"],
                "kind": "tempo",
                "title": TEMPO_HACKS_RAW[4]["title"],
                "stage": TEMPO_HACKS_RAW[4]["stage"],
                "tip": TEMPO_HACKS_RAW[4]["tip"],
                "icons": _build_icons(catalog, champion_ids=["DA_TwistedFate19"], max_icons=2),
            },
        ):
            if fallback["id"] not in seen_tip_ids:
                tempo_and_unlock_tips.append(fallback)
                seen_tip_ids.add(fallback["id"])
            if len(tempo_and_unlock_tips) >= 4:
                break

    tempo_and_unlock_tips = tempo_and_unlock_tips[:7]

    # Matched top archetype for summary enrichment
    comp_by_id = {c.id: c for c in comps}
    top_comp_names = [comp_by_id[cid].name for cid, _ in comp_freq.most_common(3) if cid in comp_by_id]
    matched_archetypes = _match_archetypes_for_entities(played_champ_ids, played_trait_ids, top_comp_names)

    summary_parts: list[str] = []
    if total_tiered > 0:
        sa_pct = round((s_cnt + a_cnt) / total_tiered * 100)
        summary_parts.append(
            f"Kiểm định {total_tiered} trang bị trong {total_games} trận: {sa_pct}% đạt hạng S/A ({s_cnt}S · {a_cnt}A · {b_cnt}B · {c_cnt}C), "
            f"Giảm Hồi Máu xuất hiện {anti_heal_games}/{total_games} trận."
        )
    if warnings:
        summary_parts.append(f"Phát hiện {len(warnings)} điểm cần chỉnh ngay theo Cẩm Nang Mùa 19: {warnings[0]['title']}.")
    elif matched_archetypes:
        summary_parts.append(f"Lối đánh sát nhất với giáo án {matched_archetypes[0]['name']} — bám chắc checklist xếp bài và BiS chuẩn bên dưới.")
    else:
        summary_parts.append("Kỷ luật ghép đồ và khung bài Mùa 19 khá ổn định; tối ưu thêm vị trí xếp bài góc để nâng tỷ lệ Top 1.")

    return {
        "summary": " ".join(summary_parts),
        "item_audit": {
            "s_tier_count": s_cnt,
            "a_tier_count": a_cnt,
            "b_tier_count": b_cnt,
            "c_tier_count": c_cnt,
            "anti_heal_games": anti_heal_games,
            "total_games": total_games,
            "warnings": warnings[:5],
            "highlights": highlights[:4],
        },
        "champion_bis_guides": champion_bis_guides,
        "positioning_checklist": positioning_checklist,
        "counter_positioning": all_counters,
        "tempo_and_unlock_tips": tempo_and_unlock_tips,
        "flex_tank_notes": {
            "top_flex": top_flex_list,
            "traps": traps_list,
            "detected_traps": detected_traps,
        },
    }


def build_kb_coaching_tips(
    kb_insights: dict[str, Any],
    played_champ_ids: set[str],
    played_trait_ids: set[str],
    comp_names: list[str],
    *,
    max_tips: int = 3,
) -> list[CoachingTip]:
    """Convert real match-detected Set 19 KB signals into up to 2–3 actionable CoachingTips."""
    out: list[CoachingTip] = []
    audit = kb_insights.get("item_audit") or {}
    total_games = int(audit.get("total_games") or 0)
    if total_games <= 0:
        return out

    for warn in audit.get("warnings") or []:
        if len(out) >= max_tips:
            break
        sev = warn.get("severity")
        tip_sev = "critical" if sev == "critical" else "warning"
        out.append(
            CoachingTip(
                severity=tip_sev,  # type: ignore[arg-type]
                category="Cẩm Nang Mùa 19",
                title=str(warn.get("title") or "Tối ưu theo Cẩm Nang Mùa 19"),
                metric=(
                    f"{audit.get('s_tier_count', 0)}S / {audit.get('a_tier_count', 0)}A / "
                    f"{audit.get('c_tier_count', 0)}C · Chống hồi máu {audit.get('anti_heal_games', 0)}/{total_games}"
                ),
                advice=str(warn.get("detail") or ""),
            )
        )

    if len(out) < 2:
        matched_archs = _match_archetypes_for_entities(played_champ_ids, played_trait_ids, comp_names)
        if matched_archs:
            arch = matched_archs[0]
            out.append(
                CoachingTip(
                    severity="info",
                    category="Giáo án Mùa 19",
                    title=f"Điều kiện thắng {arch['name']}",
                    metric=arch["carries_and_tanks"][:64],
                    advice=f"{arch['strategy']} Điều kiện thắng: {arch['win_condition']}",
                )
            )

    return out[:max_tips]


def build_gemini_kb_context(
    kb_insights: dict[str, Any],
    top_carry_id: str | None,
    top_comp_names: list[str],
    catalog: KBCatalogProtocol,
) -> str:
    """Build a compact Set 19 Knowledge Base context snippet for Gemini summary polishing."""
    lines: list[str] = [
        "Meta Mùa 19 (Nhạc Hội Muôn Màu): Vương Miện Hoàng Gia (+25% hồi máu/khiên) & Giáp Tâm Linh thống trị Tank; "
        "Huyết Kiếm (35% hút máu) & Quyền Năng Khổng Lồ (+15% máu/miễn CC) lõi Đấu Sĩ; Bùa Xanh hạng S (trừ Zeri/Beach Pop); "
        "Sona không đánh thường (tránh Shojin/Nashor); Đồ Tể tránh đồ tốc đánh sớm."
    ]
    audit = kb_insights.get("item_audit") or {}
    if audit.get("total_games", 0) > 0:
        lines.append(
            f"Trang bị người chơi: {audit.get('s_tier_count', 0)}S/{audit.get('a_tier_count', 0)}A/"
            f"{audit.get('b_tier_count', 0)}B/{audit.get('c_tier_count', 0)}C, "
            f"Giảm Hồi Máu {audit.get('anti_heal_games', 0)}/{audit.get('total_games', 0)} trận."
        )
        warns = [w.get("title", "") for w in (audit.get("warnings") or [])[:2] if w.get("title")]
        if warns:
            lines.append("Cảnh báo KB phát hiện: " + "; ".join(warns) + ".")

    if top_carry_id:
        ch = _resolve_champ_obj(catalog, top_carry_id)
        spec = CHAMPION_BIS_RAW.get(ch.id if ch else top_carry_id)
        if spec:
            cname = ch.name if ch else top_carry_id
            lines.append(f"BiS {cname}: {spec['note']}")

    if top_comp_names:
        lines.append(f"Bài hay chơi: {', '.join(top_comp_names[:2])}.")

    return " ".join(lines)[:700]


# =============================================================================
# LIVE BOARD ANALYZER (app/suggest.py -> SuggestResponse.kb_board_insights)
# =============================================================================


def analyze_board_with_kb(
    unique_ids: list[str],
    owned_items: Counter[str],
    owned_augments: dict[str, str],
    active_traits: list[CompTraitSummary],
    top_comps: list[SuggestedComp],
    catalog: KBCatalogProtocol,
) -> list[dict[str, Any]]:
    """Produce prioritized Set 19 KB coaching cards for the current 4x7 board & items."""
    board_set = set(unique_ids)
    item_set = {iid for iid, cnt in owned_items.items() if cnt > 0}
    trait_set = {t.id for t in active_traits if t.count > 0}
    active_trait_set = {t.id for t in active_traits if t.active_breakpoint is not None}

    # Resolve owned augment IDs from normalized display names/keys
    resolved_aug_ids: set[str] = set()
    for norm_k, display_v in owned_augments.items():
        for cand in (display_v, norm_k):
            aug_obj = _resolve_aug_obj(catalog, cand)
            if aug_obj is not None:
                resolved_aug_ids.add(aug_obj.id)
                break

    insights: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _add(
        iid: str,
        kind: str,
        severity: str,
        title: str,
        tip: str,
        *,
        hex_hint: str = "",
        icons: list[dict[str, str]] | None = None,
    ) -> None:
        if iid in seen_ids:
            return
        seen_ids.add(iid)
        insights.append(
            {
                "id": iid,
                "kind": kind,
                "severity": severity,
                "hex_hint": hex_hint,
                "title": title,
                "tip": tip,
                "icons": icons or [],
            }
        )

    # 1. CRITICAL & WARNING ITEM / TANK CHECKS
    if "DA_Sona19" in board_set and (item_set & SONA_AVOID_ITEMS):
        bad_its = sorted(item_set & SONA_AVOID_ITEMS)
        _add(
            "board_warn_sona_bad_items",
            "warning",
            "critical",
            "Cảnh báo Sona: Không lắp Shojin / Nanh Nashor!",
            "Sona (7g) KHÔNG đánh thường và tự chuyển toàn bộ SMCK & Tốc Đánh sang SMPT. Hãy đổi sang Bùa Xanh, Găng Bảo Thạch, Vô Cực Kiếm hoặc Kiếm Tử Thần.",
            icons=_build_icons(
                catalog,
                champion_ids=["DA_Sona19"],
                item_ids=bad_its + ["DA_BlueBuff"],
                max_icons=4,
            ),
        )

    slayer_units_on_board = [
        cid
        for cid in unique_ids
        if (ch := catalog.champions.get(cid)) is not None and "DA_Mosher19" in ch.traits
    ]
    if (slayer_units_on_board or "DA_Mosher19" in trait_set) and (item_set & SLAYER_EARLY_TRAP_ITEMS):
        trap_its = sorted(item_set & SLAYER_EARLY_TRAP_ITEMS)
        _add(
            "board_warn_slayer_as",
            "warning",
            "warning",
            "Tránh bẫy đồ Tốc Đánh sớm trên Đồ Tể",
            "Đồ Tể đã tự cộng sẵn nhiều Tốc Đánh nên Cuồng Đao Guinsoo & Bùa Đỏ yếu sớm — ưu tiên Huyết Kiếm (+35% hút máu), Quyền Năng Khổng Lồ (+15% máu & miễn CC) hoặc Sterak.",
            icons=_build_icons(
                catalog,
                trait_ids=["DA_Mosher19"],
                champion_ids=slayer_units_on_board[:2],
                item_ids=trap_its + ["DA_Bloodthirster", "DA_TitansResolve"],
                max_icons=5,
            ),
        )

    if ("DA_Zeri19" in board_set or "DA_OceanSong19" in active_trait_set) and "DA_BlueBuff" in item_set:
        _add(
            "board_warn_blue_buff_exception",
            "warning",
            "warning",
            "Ngoại lệ Bùa Xanh trên Zeri / Beach Pop",
            "Zeri và tộc Beach Pop đã có sẵn cơ chế cộng Tốc Đánh / Năng lượng nội tại — ưu tiên đồ sát thương (Vô Cực, Cung Xanh) hoặc Ngọn Giáo Shojin cho Beach Pop.",
            icons=_build_icons(
                catalog,
                champion_ids=["DA_Zeri19"] if "DA_Zeri19" in board_set else [],
                trait_ids=["DA_OceanSong19"] if "DA_OceanSong19" in active_trait_set else [],
                item_ids=["DA_BlueBuff"],
                max_icons=4,
            ),
        )

    if "DA_Karthus19" in board_set and (item_set & KARTHUS_AVOID_ITEMS):
        _add(
            "board_warn_karthus_mana",
            "warning",
            "warning",
            "Karthus ưu tiên SMPT thuần thay vì Shojin/Bùa Xanh",
            "Lắp Găng Bảo Thạch + Mũ Phù Thủy Rabadon + Chùy Đoản Côn để Karthus dồn chết mục tiêu thay vì ghép đồ hồi năng lượng.",
            icons=_build_icons(
                catalog,
                champion_ids=["DA_Karthus19"],
                item_ids=["DA_JeweledGauntlet", "DA_RabadonsDeathcap", "DA_StrikersFlail"],
                max_icons=4,
            ),
        )

    if "DA_Qiyana19" in board_set and "DA_InfinityEdge" in item_set and "DA_Deathblade" not in item_set:
        _add(
            "board_warn_qiyana_ie",
            "warning",
            "warning",
            "Qiyana: Kiếm Tử Thần mạnh hơn Vô Cực Kiếm",
            "Nếu chơi Qiyana chủ lực sát thương, ưu tiên Kiếm Tử Thần > Vô Cực Kiếm; nếu đánh chuỗi thua farm vàng, lắp đồ hồi năng lượng + sinh tồn.",
            icons=_build_icons(
                catalog,
                champion_ids=["DA_Qiyana19"],
                item_ids=["DA_Deathblade", "DA_InfinityEdge"],
                max_icons=3,
            ),
        )

    completed_owned = [
        iid
        for iid in item_set
        if (it := catalog.items.get(iid)) is not None and it.category in {"craftable", "artifact"}
    ]
    if len(completed_owned) >= 3 and not (item_set & ANTI_HEAL_ITEM_IDS):
        _add(
            "board_warn_no_antiheal",
            "warning",
            "warning",
            "Bàn cờ chưa có trang bị Giảm Hồi Máu",
            "Meta Mùa 19 có nhiều Tank Vương Miện Hoàng Gia + Giáp Tâm Linh — hãy bổ sung sớm Quỷ Thư Morello (hạng S), Bùa Đỏ (hạng A) hoặc Áo Choàng Lửa.",
            icons=_build_icons(
                catalog,
                item_ids=["DA_Morellonomicon", "DA_RedBuff", "DA_SunfireCape"],
                max_icons=3,
            ),
        )

    c_tier_selected = [iid for iid in item_set if ITEM_TIER_MAP.get(iid) == "C"]
    if c_tier_selected:
        c_names = ", ".join(
            (catalog.items[iid].name if iid in catalog.items else iid) for iid in c_tier_selected[:3]
        )
        _add(
            "board_warn_c_tier",
            "warning",
            "warning",
            f"Trang bị hạng C đang chọn: {c_names}",
            "Các món hạng C chỉ nên ghép tình huống (hoặc khi dư mảnh). Nếu còn lựa chọn, ưu tiên đồ hạng S/A như Bùa Xanh, Quỷ Thư Morello, Vương Miện Hoàng Gia, Thú Tượng, Giáp Tâm Linh.",
            icons=_build_icons(catalog, item_ids=c_tier_selected[:3], max_icons=3),
        )

    # Tank Traps (Shyvana / Dr. Mundo)
    if "DA_Shyvana19" in board_set:
        _add(
            "board_trap_shyvana",
            "tank",
            "warning",
            "Bẫy Solo Tank: Shyvana rất mỏng nếu tank một mình",
            FLEX_TANKS_RAW["traps"][0]["note"],
            icons=_build_icons(catalog, champion_ids=["DA_Shyvana19", "DA_Amumu19", "DA_Tibbers19"], max_icons=3),
        )
    if "DA_DrMundo19" in board_set:
        _add(
            "board_trap_mundo",
            "tank",
            "warning",
            "Lưu ý Dr. Mundo: Cần tích máu 1–2 vòng ở giữa hàng 1",
            FLEX_TANKS_RAW["traps"][1]["note"],
            icons=_build_icons(catalog, champion_ids=["DA_DrMundo19"], max_icons=2),
        )

    # 2. EXACT HEX POSITIONING RULES FOR UNITS/TRAITS ON BOARD
    for rule in POSITIONING_RULES_RAW:
        matched_champs = [cid for cid in rule["champion_ids"] if cid in board_set]
        matched_traits = [tid for tid in rule["trait_ids"] if tid in active_trait_set]
        if matched_champs or matched_traits:
            _add(
                f"board_{rule['id']}",
                "positioning",
                "info",
                rule["title"],
                rule["tip"],
                hex_hint=rule["hex_hint"],
                icons=_build_icons(
                    catalog,
                    champion_ids=(matched_champs or rule["champion_ids"])[:3],
                    trait_ids=(matched_traits or rule["trait_ids"])[:2],
                    max_icons=4,
                ),
            )

    # 3. HIDDEN CHAMPION-ITEM SYNERGIES FOR UNITS ON BOARD
    for syn in CHAMPION_ITEM_SYNERGIES_RAW:
        cid = syn["champion_id"]
        if cid in board_set:
            ch = _resolve_champ_obj(catalog, cid)
            cname = ch.name if ch else cid
            _add(
                f"board_syn_{cid}",
                "synergy",
                "synergy",
                f"Cơ chế ẩn trang bị: {cname}",
                syn["mechanic"],
                icons=_build_icons(
                    catalog,
                    champion_ids=[cid],
                    item_ids=syn["recommended_item_ids"][:3],
                    max_icons=4,
                ),
            )

    # Augment / Artifact synergies triggered by board, items, or augments
    for syn in AUGMENT_ARTIFACT_SYNERGIES_RAW:
        hit_aug = bool(resolved_aug_ids & set(syn["augment_ids"]))
        hit_art = syn["kind"] == "artifact" and bool(item_set & set(syn["item_ids"]))
        hit_combo = bool(board_set & set(syn["champion_ids"])) and (
            hit_aug or bool(item_set & set(syn["item_ids"]))
        )
        if hit_aug or hit_art or hit_combo:
            _add(
                f"board_{syn['id']}",
                "synergy",
                "synergy",
                syn["title"],
                syn["tip"],
                icons=_build_icons(
                    catalog,
                    augment_ids=syn["augment_ids"][:2],
                    item_ids=syn["item_ids"][:2],
                    champion_ids=syn["champion_ids"][:2],
                    max_icons=5,
                ),
            )

    # 4. UNLOCK SHORTCUTS & TOP 5 FLEX TANK HIGHLIGHTS
    for rule in UNLOCK_RULES_RAW:
        if not rule["champion_id"]:
            continue
        trigger_cids = {rule["champion_id"], *rule["related_champion_ids"]}
        if board_set & trigger_cids:
            _add(
                f"board_{rule['id']}",
                "unlock",
                "info",
                rule["title"],
                rule["tip"],
                icons=_build_icons(
                    catalog,
                    champion_ids=[rule["champion_id"], *rule["related_champion_ids"][:2]],
                    max_icons=4,
                ),
            )

    for hack in TEMPO_HACKS_RAW:
        if board_set & set(hack.get("champion_ids", [])):
            _add(
                f"board_{hack['id']}",
                "unlock",
                "synergy",
                hack["title"],
                hack["tip"],
                icons=_build_icons(
                    catalog,
                    champion_ids=hack.get("champion_ids", [])[:2],
                    trait_ids=hack.get("trait_ids", [])[:2],
                    max_icons=4,
                ),
            )

    top_flex_on_board = [cid for cid in unique_ids if cid in _TOP_FLEX_TANK_IDS]
    if top_flex_on_board:
        names = ", ".join(
            (catalog.champions[cid].name if cid in catalog.champions else cid)
            for cid in top_flex_on_board[:3]
        )
        _add(
            "board_top_flex_tanks",
            "tank",
            "synergy",
            f"Đang sở hữu Tank Flex Top 5: {names}",
            "Các Tank Flex hàng đầu Mùa 19 (Amumu, K'Sante, Garen, Alistar, Rell) giữ máu và xoay bài cực kỳ mượt — ưu tiên Vương Miện Hoàng Gia, Thú Tượng Thạch Giáp và Giáp Tâm Linh.",
            icons=_build_icons(
                catalog,
                champion_ids=top_flex_on_board[:3],
                item_ids=["DA_GargoyleStoneplate", "DA_Crownguard", "DA_SpiritVisage"],
                max_icons=5,
            ),
        )

    # 5. MATCHED COMP ARCHETYPE WIN CONDITION
    top_comp_names = [c.name for c in top_comps[:3] if c.match_score > 0]
    matched_archs = _match_archetypes_for_entities(board_set, trait_set, top_comp_names)
    if matched_archs:
        arch = matched_archs[0]
        _add(
            f"board_{arch['id']}",
            "archetype",
            "info",
            f"Giáo án Mùa 19 phù hợp: {arch['name']}",
            f"{arch['carries_and_tanks']} {arch['win_condition']}",
            icons=_build_icons(
                catalog,
                champion_ids=arch["key_champion_ids"][:4],
                trait_ids=arch["key_trait_ids"][:2],
                max_icons=5,
            ),
        )

    # Sort cleanly by actionable priority
    prio_map = {
        ("warning", "critical"): 0,
        ("warning", "warning"): 1,
        ("tank", "warning"): 2,
        ("positioning", "info"): 3,
        ("synergy", "synergy"): 4,
        ("unlock", "synergy"): 5,
        ("unlock", "info"): 6,
        ("tank", "synergy"): 7,
        ("archetype", "info"): 8,
    }
    insights.sort(key=lambda item: prio_map.get((item["kind"], item["severity"]), 9))
    return insights[:14]


__all__ = [
    "ANTI_HEAL_ITEM_IDS",
    "AUGMENT_ARTIFACT_SYNERGIES_RAW",
    "CHAMPION_BIS_RAW",
    "CHAMPION_ITEM_SYNERGIES_RAW",
    "COMP_ARCHETYPES_RAW",
    "COUNTER_POSITIONING_RAW",
    "FLEX_TANKS_RAW",
    "ITEM_META_CHANGES_RAW",
    "ITEM_RULES_RAW",
    "ITEM_TIER_LIST_RAW",
    "ITEM_TIER_MAP",
    "POSITIONING_RULES_RAW",
    "SET_NAME_VI",
    "SET_NUMBER",
    "SONA_AVOID_ITEMS",
    "TEMPO_HACKS_RAW",
    "UNLOCK_RULES_RAW",
    "analyze_board_with_kb",
    "analyze_player_with_kb",
    "build_gemini_kb_context",
    "build_kb_export_payload",
    "build_kb_coaching_tips",
    "get_champion_bis_for_player",
]
