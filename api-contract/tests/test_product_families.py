"""Family-level recognition cases. These strings do not register products or offers."""
import pytest

from dynamic_backend.identification import identify, match_identity


@pytest.mark.parametrize("listing,brand,source,other", [
    ("小米（MI）Redmi K90 至尊版 16GB+512GB", "红米", "K90 至尊版", "K90 Max"),
    ("一加 Ace6T 16+512GB", "一加", "Ace6T", "Ace6"),
    ("vivo iQOO Neo 10 Pro+ 16+512GB", "iQOO", "Neo 10 Pro+", "Neo 10 Pro"),
    ("OPPO Find X9s Pro 16+512GB", "OPPO", "Find X9s Pro", "Find X9 Pro"),
    ("真我 GT8 Pro 16+512GB", "Realme", "GT8 Pro", "GT8"),
    ("华为 Mate X7 典藏版 16+512GB", "华为", "Mate X7 典藏版", "Mate X7"),
    ("荣耀 Magic8 至臻版 16+512GB", "荣耀", "Magic8 至臻版", "Magic8"),
    ("红魔 11 Pro 16+512GB", "红魔", "11 Pro", "11"),
    ("vivo X300s 16+512GB", "vivo", "X300s", "X300"),
])
def test_listing_matches_exact_socpk_name_only(listing, brand, source, other):
    target = identify(listing)
    assert target.category == "phone" and target.status == "identified"
    assert target.attributes == {"ram_gb": "16", "storage_gb": "512"}
    good = identify(source, brand=brand, source_kind="media")
    wrong = identify(other, brand=brand, source_kind="media")
    assert match_identity(target, good)[0] == "model_reference"
    assert match_identity(target, wrong)[0] == "rejected"


@pytest.mark.parametrize("title,category,attribute", [
    ("联想小新 Pro 16 2026 32G 1T", "laptop", {"storage_gb":"1024", "ram_gb":"32"}),
    ("华硕无畏16SE 2026 16G 512G", "laptop", {"storage_gb":"512", "ram_gb":"16"}),
    ("科大讯飞平板 T90 Lite 8+256G", "tablet", {"storage_gb":"256", "ram_gb":"8"}),
    ("Apple iPad Air 11英寸 M4 256GB", "tablet", {"storage_gb":"256"}),
    ("华为 FreeBuds SE 4 ANC 蓝牙耳机", "headphones", {}),
    ("漫步者 LolliClip SE 无线耳机", "headphones", {}),
    ("大疆 Osmo Nano 标准版 128G", "camera", {"storage_gb":"128", "package":"standard"}),
    ("影石 Insta360 Ace Pro 2 运动相机", "camera", {}),
])
def test_cross_category_model_with_selected_capacity(title, category, attribute):
    item = identify(title)
    assert item.status == "identified" and item.category == category
    assert item.attributes == attribute


@pytest.mark.parametrize("title", [
    "Apple AirPods 4 保护盒", "适用于华为MatePad Pro 12.2", "联想小新14 键盘膜",
    "Redmi K90 青春版", "iPhone 17 Ultra", "iPhone 17 Pro Lite", "荣耀Magic7 RSR",
    "华为 FreeBuds 6 Pro", "华为 MatePad SE 11/12", "联想小新14/16", "OPPO Find X9/Pro",
    "科大讯飞 T90 Lite/Pro", "影石 Insta360 X5 镜头盖", "联想小新 14 Pro Max",
])
def test_ambiguous_titles_and_accessories_cannot_resolve_to_base_model(title):
    assert identify(title).status != "identified"


def test_series_and_chip_suffixes_are_not_lost():
    for left,right in [
        ("联想小新14", "联想小新14SE"),
        ("华硕无畏14", "华硕天选14"),
        ("华为 FreeBuds SE 4 ANC", "华为 FreeBuds SE 4"),
        ("Apple iPad Air 11英寸 M4", "Apple iPad Air 11英寸 M3"),
        ("科大讯飞 S90 Pro", "科大讯飞 S90 Lite"),
    ]:
        assert match_identity(identify(left), identify(right))[0] == "rejected"

@pytest.mark.parametrize("title, brand, model, rival", [
    ("小米11青春版 二手5G手机 骁龙780G 冰峰黑提 8+128GB", "小米", "小米11青春版", "小米11"),
    ("华为（HUAWEI）二手 Pura X 2025新款 折叠屏 零度白 95新 12+512G", "华为", "Pura X", "Pura X Pro"),
    ("三星w23折叠屏 5G非凡陶瓷 尊奢铰链 16G+512G", "三星", "W23", "W24"),
    ("OPPO 二手 Find N2 Flip 16+512G", "OPPO", "Find N2 Flip", "Find N2"),
    ("荣耀荣耀二手 Magic Vs 2 绒黑色 12+256G", "荣耀", "Magic Vs 2", "Magic V2"),
])
def test_public_foldable_and_youth_title_coverage(title, brand, model, rival):
    item = identify(title)
    assert item.status == "identified" and item.category == "phone"
    assert match_identity(item, identify(model, brand=brand, source_kind="media"))[0] == "model_reference"
    assert match_identity(item, identify(rival, brand=brand, source_kind="media"))[0] == "rejected"


@pytest.mark.parametrize("title", [
    "OPPO Find N2/N2 Flip 5G折叠屏",
    "荣耀（HONOR）二手折叠屏 Magic Vs/Magic Vs 2/Magic V2 荣耀Magic Vs 2",
    "华为 Pura X 青春版", "三星 W23 兼容手机壳", "OPPO Find N2 Ultra Max",
    "荣耀 Magic V2 保护壳"
])
def test_new_families_do_not_collapse_ambiguity_or_accessories(title):
    assert identify(title).status != "identified"


def test_virtual_memory_label_does_not_swallow_previous_real_storage():
    from dynamic_backend.identification import capacity_attributes
    assert capacity_attributes("荣耀 8+256GB 扩展内存 8GB") == {"ram_gb": "8", "storage_gb": "256"}
