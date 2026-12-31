"""Family grammars for listing titles. Product numbers always come from the source."""
import re


# A product advertised as compatible with a second brand is not made by that brand.
_COMPATIBILITY = re.compile(r"适用(?:于)?|兼容|适配|\bfor\b", re.I)
_ACCESSORY = re.compile(
    r"保护壳|手机壳|保护套|保护盒|耳机套|替换耳垫|耳机硅胶套|钢化膜|贴膜|屏幕总成|键盘膜|"
    r"笔记本包|电脑包|内胆包|电脑支架|散热底座|平板支架|耳机仓外壳|充电盒保护|"
    r"镜头盖|转接头|防尘塞|耳机配件|适用.+(?:外壳|充电器|充电盒|数据线)"
)


def is_accessory(text):
    return bool(_ACCESSORY.search(text) or _COMPATIBILITY.match(text.strip()))


def model_text(text):
    # Remove promotion banners but retain model and version names in brackets.
    return re.sub(r"【[^】]{0,30}(?:补贴|国补|立省|热销|销量|同款|新品上市)[^】]{0,30}】", " ",
                  _COMPATIBILITY.split(text, maxsplit=1)[0])


# Do not silently downgrade a more specific model or compact multi-model expression.
_END = (r"(?![a-z0-9+]|\s*(?:[/、]\s*)?"
        r"(?:Pro|Plus|Max|Mini|Ultra|SE\b|Lite|Air\b|Fold|Flip|Edge|极速版|典藏版|至尊版|尊享版))")
_YEAR = r"(?:\s*(?:锐龙版|英特尔版|鸿蒙版|斗战版))?(?:\s*20\d{2})?"
_LAPTOP = {
    "lenovo": r"(?:ThinkBook\s*\d{2}(?:\+|p|x)?|ThinkPad\s*[A-Z]\d{2}(?:s|p)?|"
              r"拯救者\s*[YR]\d{4}(?:P|X|K)?|小新\s*(?:Pro|Air)?\s*\d{2}(?:SE|s|Plus)?|来酷\s*Air\s*\d{2})",
    "asus": r"(?:无畏|天选|灵耀)\s*(?:Pro|Air)?\s*\d{1,2}(?:SE|s|Plus)?",
    "mechrevo": r"(?:无界|蛟龙|极光)\s*(?:Pro)?\s*\d{2}(?:S|X|Pro)?",
    "huawei": r"MateBook\s*(?:D|X)?\s*\d{2}(?:s|Pro)?",
    "acer": r"非凡\s*(?:Pro|Go)?\s*\d{2}",
    "machenike": r"(?:星辰|曙光)\s*\d{2}(?:Pro)?",
    "eben": r"X\d{2}\s*(?:Lite|Pro)?",
    "dell": r"(?:XPS|Inspiron|灵越)\s*\d{2,4}(?:\s*Plus)?",
}
_TABLET = {
    "iflytek": r"(?:[STPX]\d{2})\s*(?:Pro|Lite|Max)?",
    "huawei": r"MatePad\s*(?:Air|SE|Pro)?\s*\d{1,2}(?:\.\d)?(?:\s*英寸)?(?:\s*焕新版)?",
    "xiaomi": r"(?:小米平板|Xiaomi\s*Pad|Redmi\s*Pad|红米平板)\s*\d{1,2}(?:\s*(?:Pro|Max|Ultra|S))?",
    "samsung": r"(?:Galaxy\s*)?Tab\s*[SA]\d{1,2}(?:\s*(?:Ultra|FE|\+))?",
    "iqoo": r"Pad\s*(?:\d{1,2}(?:\s*Pro)?|Pro\s*\d{1,2}\.\d(?:英寸)?)",
    "apple": r"iPad\s*(?:Pro|Air|mini)?\s*(?:\d{1,2}(?:\.\d)?\s*(?:英寸|inch)\s*)?"
             r"\(?[MA]\d{1,2}(?:\s*(?:Pro|Max))?",
}
_AUDIO = {
    "apple": r"AirPods\s*(?:Pro\s*)?\d{1,2}(?:\s*(?:ANC|主动降噪版|降噪版))?",
    "huawei": r"FreeBuds\s*(?:SE|Pro)?\s*\d{1,2}(?:[iS])?(?:\s*ANC)?",
    "xiaomi": r"(?:Redmi|Xiaomi|小米)\s*Buds\s*\d{1,2}(?:\s*(?:Pro|Lite|青春版))?",
    "samsung": r"(?:Galaxy\s*)?Buds\s*\d{1,2}(?:\s*Pro)?",
    "edifier": r"(?:LolliClip|X\s*Clip)(?:\s*(?:SE|Pro))?",
    "baseus": r"MC\d{1,2}[A-Z]?(?:先锋版)?",
    "sanag": r"S\d{1,2}[A-Z]?(?:Ultra|Pro)?",
    "weilide": r"S\d{1,2}(?:Ultra|Pro)?",
}
_CAMERA = {
    "insta360": r"(?:Ace\s*(?:Pro\s*)?\d{1,2}|X\d{1,2}(?:\s*Air)?|Luna\s*Ultra)",
    "dji": r"Osmo\s*Nano(?:\s*\d{1,2}(?!\d|\s*(?:GB|G)))?",
}


def family_matches(brand, text):
    """Use explicit family markers. Never infer absent generations from the year of sale."""
    for category, patterns in (("laptop", _LAPTOP), ("tablet", _TABLET),
                               ("headphones", _AUDIO), ("camera", _CAMERA)):
        if brand not in patterns:
            continue
        pattern = patterns[brand] + (_YEAR if category == "laptop" else "")
        for match in re.finditer(pattern + _END, text, re.I):
            name = " ".join(match[0].replace("(", " ").replace("英寸", " ").split())
            # Preserve CJK family markers and decimal display sizes in the key.
            # A latin-only slug would merge unrelated series like 小新14 and 拯救者14.
            identifier = name.lower().replace("+", "plus").replace(".", "dot")
            identifier = "".join(c if c.isascii() else f"u{ord(c):x}" for c in identifier if c.isalnum())
            yield identifier, name, category


# New device families derive their actual model from the title, without a
# preset catalogue. Only run once the enclosing brand is unambiguous.
_EXTRA_PHONE = {
    "huawei": r"(?<![a-z0-9])(Pura\s*X)(?:\s*(典藏版|Ultra|Pro|Collector))?",
    "samsung": r"(?<![a-z0-9])(W\d{2})(?:\s*(Fold|Flip))?",
    "honor": r"(?<![a-z0-9])(Magic\s*Vs(?:\s*\d{1,2})?|Magic\s*V\s*\d{1,2})(?:\s*(Flip|Lite|Pro|Ultimate|至臻版))?",
    "oppo": r"(?<![a-z0-9])(Find\s*N\d{1,2})(?:\s*(Flip|Pro|Ultra))?",
    "xiaomi": r"(?<![a-z0-9])(?:小米|Xiaomi)\s*(\d{1,3})\s*(青春版)",
}


def extra_phone_matches(brand, text):
    """Match explicit folding/edition tokens even after a retailer descriptor."""
    pattern = _EXTRA_PHONE.get(brand)
    if not pattern:
        return
    end = _END + r"(?!\s*(?:青春版|尊享版|极速版|典藏|定制版))"
    for hit in re.finditer(pattern + end, text, re.I):
        name = re.sub(r"\s+", " ", hit[1]).strip()
        suffix = hit[2] or ""
        if brand == "xiaomi":
            name = "Xiaomi " + name
        elif brand == "huawei":
            name = "Pura X"
        elif brand == "honor":
            name = re.sub(r"(?i)^Magic\s*V(s?)\s*(\d*)$", lambda m: "Honor Magic V" + m[1].lower() + m[2], name)
        elif brand == "oppo":
            name = re.sub(r"(?i)^Find\s*N(\d+)$", r"OPPO Find N\1", name)
        elif brand == "samsung":
            name = name.upper()
        code = "".join((name + suffix).lower().split())
        code = code.replace("典藏版", "collector").replace("至臻版", "ultimate").replace("青春版", "youth")
        yield code, name + (" " + suffix if suffix else ""), "phone"
