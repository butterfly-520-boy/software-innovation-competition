package com.example.digitalselection

import com.example.digitalselection.data.ShelfProduct
import com.example.digitalselection.ui.ShelfSearchIndex
import java.text.Normalizer
import java.util.Locale
import kotlin.system.measureNanoTime
import org.junit.Assert.assertEquals
import org.junit.Test

/** Desktop JVM microbenchmark: copies the tracked 641178e query path for comparison. */
class WorkspaceSearchBenchmarkTest {
    private val aliases = mapOf(
        "Apple" to "苹果 iPhone Mac MacBook iPad AirPods", "小米" to "xiaomi redmi 红米",
        "联想" to "lenovo thinkpad 小新 拯救者", "华为" to "huawei mate",
        "索尼" to "sony", "华硕" to "asus rog", "大疆" to "dji osmo", "三星" to "samsung galaxy"
    )
    private fun fold(value: String) = Normalizer.normalize(value,Normalizer.Form.NFKC).lowercase(Locale.ROOT)
    private fun subsequence(q: String, token: String): Boolean {
        var at=0
        for (c in token) if (q[at]==c && ++at==q.length) return true
        return false
    }
    private fun oldSearch(items: List<ShelfProduct>, query: String): List<ShelfProduct> {
        val terms = fold(query).trim().split(Regex("\\s+")).filter(String::isNotBlank)
        if (terms.isEmpty()) return items
        data class Match(val product: ShelfProduct,val score: Int)
        return items.mapNotNull { item ->
            val head=fold(item.title)
            val index=fold(listOfNotNull(item.title,item.brand,aliases[item.brand],item.sku).joinToString(" "))
            val scores=terms.map { term ->
                if (head.startsWith(term)) 8 else if (head.contains(term)) 6 else if (index.contains(term)) 4
                else if (term.length>=3 && term.all { it in 'a'..'z' || it in '0'..'9' } &&
                    index.split(Regex("[^a-z0-9]+")).any { it.isNotEmpty() && subsequence(term,it) }) 1 else 0
            }
            if (scores.contains(0)) null else Match(item,scores.sum())
        }.sortedByDescending { it.score }.map { it.product }
    }

    @Test fun indexedSearchMatchesReferenceAndReportsOnlyDesktopTiming() {
        val families=listOf("Apple" to "iPhone Pro","小米" to "Redmi K","联想" to "ThinkPad",
            "华为" to "Mate","索尼" to "WH XM","华硕" to "ROG","大疆" to "Osmo","三星" to "Galaxy")
        val items=(0 until 480).map { i ->
            val (brand,family)=families[i%families.size]
            ShelfProduct((10_0000+i).toString(),"$brand $family $i 256GB","",null,brand)
        }
        val queries=(families.flatMap { listOf(it.first,it.second,it.second.take(3).uppercase(Locale.ROOT)) } +
            listOf("ＩＰＨＯＮＥ","xiaomi","sony","256GB","128GB","not-found","  ","100001",
                "联想 256GB","hua","sny","苹果","dji","galaxy","rog","WH XM")).distinct()
        lateinit var index:ShelfSearchIndex
        val build=measureNanoTime { index=ShelfSearchIndex(items) }
        for (q in queries) assertEquals("query=$q",oldSearch(items,q),index.search(q))
        var check=0
        fun legacy() { for (q in queries) check+=oldSearch(items,q).size }
        fun indexed() { for (q in queries) check+=index.search(q).size }
        repeat(3) { legacy(); indexed() }
        val original=mutableListOf<Long>(); val optimized=mutableListOf<Long>()
        repeat(9) { n ->
            if (n%2==0) { original+=measureNanoTime { legacy() }; optimized+=measureNanoTime { indexed() } }
            else { optimized+=measureNanoTime { indexed() }; original+=measureNanoTime { legacy() } }
        }
        val before=original.sorted()[4]/1_000_000.0
        val after=optimized.sorted()[4]/1_000_000.0
        println("WORKSPACE_SEARCH_BENCHMARK size=${items.size} queries=${queries.size} warmup=3 rounds=9 baseline_median_ms=$before indexed_median_ms=$after index_build_ms=${build/1_000_000.0} checksum=$check")
    }
}
