"""Unseen product split. Never import this file into the detectors."""

SONY = "price-media/live-final/http-verification.json"


def load(jd, source, read, battery, battery_url, task):
    jd("10237072138450", "华为 Mate 90 Pro", "12GB+512GB")
    jd("10237061069170", "华为 Mate 90", "12GB+256GB")
    jd("100430693784", "华硕无畏 16 锐龙版 2026", "16G 512G")
    jd("100214523781", "E人E本 X14 Lite", "16G+1T")
    jd("100413479658", "机械革命无界 14X 斗战版", "16G 512G")
    jd("100244024161", "科大讯飞 T90 Lite", "8+512G")
    jd("100327459115", "iQOO Pad Pro 8.8 英寸", "16GB+512GB")
    jd("100244024171", "科大讯飞 T90 Pro", "12+512G")
    jd("100423126528", "JBL CLIPS 琉璃扣")
    jd("100279374489", "漫步者 LolliClip SE")
    jd("100070499618", "大疆 Osmo Pocket 3 标准版")
    jd("100217251591", "大疆 Osmo Action 6")
    jd("100273043189", "影石 Luna Ultra")

    quote = next(q for q in read(SONY)["prices"]["quotes"] if q["listing_sku"] == "wh1000xm5-b")
    if (quote["market"], quote["currency"], quote["quote_kind"]) != ("US", "USD", "public_listing"):
        raise ValueError("Recheck Sony market and price class")
    source("sony-xm5", "耳机", "索尼 WH-1000XM5", SONY, quote["source_url"],
           quote["seller"] + " · " + quote["listing_sku"], collected_at=quote["collected_at"],
           facts={"price": quote["amount"] + " USD", "terms": "美国官网公开标价"})

    battery(14290, battery_url)
    battery(14363, battery_url)

    # Include informal equivalents both when a fact is present and when it is missing.
    task("jd-10237072138450", "storage ram", "storage", storage="能装几张照片没细说")
    task("jd-100430693784", "storage ram", "", storage="硬盘是 512G 的", ram="十六个 G")
    task("jd-100327459115", "storage ram price", "ram price", ram="只写了多开不卡")
    task("sony-xm5", "price terms", "")
    task("jd-100217251591", "price terms", "price terms", price="到店面议", terms="得找客服聊")
    task("socpk-14290", "protocol", "")
    task("jd-100214523781", "storage ram terms", "terms", terms="没看出参加要什么资格")
    task("jd-100423126528", "price protocol", "price protocol")
    task("jd-100070499618", "price terms", "price terms")
    task("jd-100244024161", "storage ram", "")
    task("jd-10237061069170", "storage ram price", "price", price="省下的钱能买个耳机")
    task("jd-100413479658", "storage ram", "storage ram", ram="只标了双通道", storage="可扩容")
    task("jd-100273043189", "price protocol", "price protocol", protocol="只知道能拍 8K")
    task("socpk-14363", "protocol", "", protocol="按极客湾的整机续航 5.0 跑，系统用 Android 16")
    task("jd-100279374489", "protocol", "protocol", protocol="没提怎么测的，视频里只报了结果")
    task("jd-100244024171", "storage ram price terms", "price terms")
