package com.example.digitalselection.shopping

import java.text.Normalizer

private val iphoneModel = Regex(
    """iPhone\s*(Air|\d{1,2})\s*(Pro\s*Max|Pro|Plus|mini|e)?(?=[^A-Za-z0-9]|\d{3,4}\s*(?:GB|G)|$)""",
    RegexOption.IGNORE_CASE,
)
private val disallowed = Regex(
    """手机壳|保护套|保护壳|贴膜|钢化膜|仅配件|展示机|样机|官换|二手|翻新|退货|仅拆封|\d{1,2}成新|港版|美版|日版|海外版|套装|合约机|Pro\s*[/／]\s*(?:Pro\s*)?Max|iPhone\s*\d+\s*[/／]\s*\d+""",
    RegexOption.IGNORE_CASE,
)

private fun modelKeys(value: String): Set<String> = iphoneModel.findAll(Normalizer.normalize(value, Normalizer.Form.NFKC))
    .map { match -> (match.groupValues[1] + match.groupValues[2].filterNot(Char::isWhitespace)).lowercase() }
    .toSet()

internal data class MemorySpec(val ram: Int?, val storage: Int?, val ambiguous: Boolean = false) {
    fun conflicts(other: MemorySpec): Boolean = ambiguous || other.ambiguous ||
        (storage != null && other.storage != null && storage != other.storage) ||
        (ram != null && other.ram != null && ram != other.ram)
}

private val virtualMemoryPrefix = Regex("""(?:虚拟|扩展)\s*(?:运行内存|内存|RAM)?\s*:?\s*\d+\s*GB?""", RegexOption.IGNORE_CASE)
private val virtualMemorySuffix = Regex("""\d+\s*GB?\s*(?:虚拟内存|内存扩展|扩展内存)""", RegexOption.IGNORE_CASE)
private val chipSuffix = Regex("""(?:高通(?:骁龙)?|骁龙|Snapdragon)\s*\d{3,4}\s*G(?:\s*\+)?(?![a-z\d])""", RegexOption.IGNORE_CASE)
private val memoryPair = Regex("""(?<![a-z\d.])(\d{1,2})\s*(?:GB?)?\s*\+\s*(\d{1,4})\s*([GT]B?)(?![A-Za-z])""", RegexOption.IGNORE_CASE)
private val giftData = Regex("""\d+\s*[GT]B?\s*(?:云空间|网盘|云存储|流量)|(?:云空间|网盘|云存储|流量)\s*\d+\s*[GT]B?""", RegexOption.IGNORE_CASE)
private val ramLabel = Regex("""(?:运行内存|运存|RAM)\s*:?\s*(\d{1,2})\s*GB?|(?<!\d)(\d{1,2})\s*GB?\s*(?:运行内存|运存|RAM)""", RegexOption.IGNORE_CASE)
private val diskSize = Regex("""(?<![\d.])(\d{1,4})\s*([GT]B?)(?![A-Za-z])""", RegexOption.IGNORE_CASE)
private val multipleSizes = Regex("""\d{2,4}\s*[/、]\s*\d{2,4}\s*GB?""", RegexOption.IGNORE_CASE)

// A free-standing 5G is a network label, not installed RAM. Do not infer RAM from a small number.
internal fun memorySpec(title: String): MemorySpec {
    val text = Normalizer.normalize(title, Normalizer.Form.NFKC)
        .replace(giftData, " ").replace(virtualMemoryPrefix, " ").replace(virtualMemorySuffix, " ")
        .replace(chipSuffix, " ")
        .replace(Regex("""(?:一加|OnePlus|小米|Xiaomi)\s*\d{2}T(?!B)""", RegexOption.IGNORE_CASE), " ")
        .replace(Regex("""(?<!\d)[45]G\s*\+""", RegexOption.IGNORE_CASE), " ")
    val ram = ramLabel.findAll(text).map { (it.groupValues[1] + it.groupValues[2]).toInt() }.toMutableSet()
    fun gb(value: String, unit: String) = value.toInt() * if (unit.startsWith("T", true)) 1024 else 1
    for ((left, right, unit) in memoryPair.findAll(text).map { it.destructured }) {
        if (gb(right, unit) >= 64) ram.add(left.toInt())
    }
    val disk = diskSize.findAll(text).map { gb(it.groupValues[1], it.groupValues[2]) }
        .filter { it >= 64 && it !in ram }.toSet()
    return MemorySpec(ram.singleOrNull(), disk.singleOrNull(), ram.size > 1 || disk.size > 1 ||
        ram.any { it !in 1..64 } || disk.any { it > 16384 } || multipleSizes.containsMatchIn(text))
}

internal fun isIphonePriceTarget(title: String): Boolean = modelKeys(title).size == 1 && !disallowed.containsMatchIn(title)

internal fun observedIphoneStorage(target: String, observedTitle: String): Int? =
    if (matchesIphonePrice(target, observedTitle)) memorySpec(observedTitle).storage else null

internal fun matchesIphonePrice(target: String, title: String): Boolean {
    if (!isIphonePriceTarget(target) || disallowed.containsMatchIn(title) || modelKeys(target) != modelKeys(title)) return false
    val requested = memorySpec(target)
    val observed = memorySpec(title)
    return !requested.conflicts(observed) && observed.storage != null &&
        (requested.ram == null || requested.ram == observed.ram)
}

private val androidFamily = Regex(
    """(?<![a-z0-9])(?:redmi\s*(?:k|note|turbo)?|xiaomi|galaxy\s*[sa]|mate|pura|nova|honor\s*magic|oppo\s*find\s*x|vivo\s*x|oneplus|pixel)\s*\d{1,3}""" +
        """(?:\s*(?:pro\s*(?:max|mini|xl|fold|\+)|pro|ultra|edge|fe|plus|\+|max|ultimate|至臻版|rs|xl|[asrt]))?""" +
        """(?![a-z0-9+]|\s*(?:/|pro|ultra|max|plus|edge|lite|mini|fold|典藏|至尊|尊享))"""
)
private fun normalizedTitle(title: String): String = Normalizer.normalize(title, Normalizer.Form.NFKC)
    .lowercase().trim().replace(Regex("""\s+"""), " ")

private fun phoneKeys(title: String): Set<String> {
    val normalized = normalizedTitle(title)
        .replace("红米", " redmi ").replace("小米", " xiaomi ").replace("荣耀", " honor ")
        .replace("一加", " oneplus ").replace("至尊版", " ultra ")
    return androidFamily.findAll(normalized).map { it.value.replace(" ", "").replace("+", "plus") }.toSet()
}

internal fun canCheckJdPhone(title: String): Boolean = !disallowed.containsMatchIn(title) &&
    !memorySpec(title).ambiguous && !title.contains('/') && !title.contains('／') &&
    (modelKeys(title).size + phoneKeys(title).size == 1)

// One new row after a request is not sufficient to bind its price. Require the same
// model including generation and suffix, or the entire title for unrecognised lines.
internal fun matchesJdListing(target: String, title: String): Boolean {
    if (target.isBlank() || title.isBlank() || disallowed.containsMatchIn(target) || disallowed.containsMatchIn(title)) return false
    val requested = phoneKeys(target)
    val actual = phoneKeys(title)
    if (target.contains("iphone", true) || title.contains("iphone", true)) {
        return requested.isEmpty() && actual.isEmpty() && matchesIphonePrice(target, title)
    }
    if (requested.isEmpty() && actual.isEmpty()) {
        return normalizedTitle(target) == normalizedTitle(title)
    }
    return canCheckJdPhone(target) && canCheckJdPhone(title) && requested == actual
}
