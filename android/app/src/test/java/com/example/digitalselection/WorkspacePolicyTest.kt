package com.example.digitalselection

import com.example.digitalselection.data.ShelfCategory
import com.example.digitalselection.data.ShelfPage
import com.example.digitalselection.data.ShelfProduct
import com.example.digitalselection.ui.*
import org.junit.Assert.*
import org.junit.Test
import java.text.Normalizer

/** Pure policies exercised by the actual Compose screen; no fake network success. */
class WorkspacePolicyTest {
    private fun product(sku: String,title: String = "商品 $sku",brand: String? = null) =
        ShelfProduct(sku,title,"https://item.jd.com/$sku.html",null,brand)
    private fun page(vararg skus: String,next: Int? = null) =
        ShelfPage(listOf(ShelfCategory("phone","手机","public","2026-12-31T02:00:00Z",skus.map { product(it) })),next)
    private fun ready() = ShelfLoadState().let { it.accept(it.pending!!,page("100001","100002",next=2)) }

    @Test fun aRefreshCannotReceiveAnOldPaginationResponse() {
        val old=ready().more()
        val ticket=old.pending!!
        assertSame(old,old.more())
        val refreshed=old.refresh()
        assertTrue(refreshed.stale)
        assertNull(refreshed.nextPage)
        assertFalse(refreshed.canLoadMore)
        assertSame(refreshed,refreshed.accept(ticket,page("100003",next=3)))
        val new=refreshed.accept(refreshed.pending!!,page("100004",next=2))
        assertEquals(listOf("100004"),new.categories.single().products.map { it.sku })
        assertFalse(new.stale)
        assertSame(new,new.fail(ticket))
    }

    @Test fun failedRefreshRetainsTimestampedOldRowsButNeverOldNextPage() {
        val old=ready()
        val loading=old.refresh()
        val failed=loading.fail(loading.pending!!)
        assertTrue(failed.stale && failed.failed)
        assertEquals(old.categories,failed.categories)
        assertFalse(failed.canLoadMore)
        val retry=failed.retryFailed()
        assertTrue(retry.pending!!.refresh)
        assertEquals(1,retry.pending!!.page)
        assertNotEquals(loading.pending!!.serial,retry.pending!!.serial)
        assertSame(retry,retry.accept(loading.pending!!,page("100009",next=2)))
        val completed=retry.accept(retry.pending!!,page("100006"))
        assertFalse(completed.stale || completed.failed || completed.loading)
    }

    @Test fun reenterAfterCancellationRestartsOnlyTheUnfinishedRequest() {
        val old=ready().more()
        val next=old.pending!!
        val cancelled=old.cancel(next)
        assertTrue(cancelled.loading)
        assertEquals(next.page,cancelled.pending!!.page)
        assertNotEquals(next.serial,cancelled.pending!!.serial)
        assertSame(cancelled,cancelled.accept(next,page("100004",next=3)))
        val accepted=cancelled.accept(cancelled.pending!!,page("100002","100003",next=3))
        assertEquals(listOf("100001","100002","100003"),accepted.categories.single().products.map { it.sku })
        assertEquals(3,accepted.nextPage)
    }

    @Test fun repeatAndSkippedCursorsStopWithoutDestroyingUsableRows() {
        val page2=ready().more()
        val duplicate=page2.accept(page2.pending!!,page("100001","100002",next=3))
        assertEquals(ShelfNotice.DuplicatePage,duplicate.notice)
        assertNull(duplicate.nextPage)
        assertEquals(2,duplicate.categories.single().products.size)
        for (bad in listOf(1,2,4,Int.MAX_VALUE)) {
            val result=page2.accept(page2.pending!!,page("100003",next=bad))
            assertEquals(ShelfNotice.InvalidNextPage,result.notice)
            assertFalse(result.canLoadMore)
            assertEquals(3,result.categories.single().products.size)
        }
    }

    @Test fun paginationFailureRetriesSameCursorAndKeepsFirstPage() {
        val requested=ready().more()
        val failed=requested.fail(requested.pending!!)
        assertFalse(failed.stale)
        assertFalse(failed.canLoadMore)
        val retry=failed.retryFailed()
        assertEquals(2,retry.pending!!.page)
        assertFalse(retry.pending!!.refresh)
        assertEquals(2,retry.categories.single().products.size)
    }

    @Test fun interleavedShelfAndExactQueriesPreserveSkuAndCase() {
        val phone=ShelfCategory("phone","手机","public",null,listOf(product("100001","Apple iPhone 16 Pro","Apple"),product("100002","小米 17","小米")))
        val tablet=ShelfCategory("tablet","平板","public",null,listOf(product("100003","苹果 iPad Pro","苹果"),product("100001","重复标题")))
        val listing=shelfListing(listOf(phone,tablet),"all")
        assertEquals(listOf("100001","100003","100002"),listing.map { it.sku })
        assertEquals(listOf("100003","100001"),shelfListing(listOf(phone,tablet),"tablet").map { it.sku })
        val index=ShelfSearchIndex(listing)
        assertEquals("100001",index.search("ＩＰＨＯＮＥ 16").single().sku)
        assertEquals("100002",index.search("xiaomi").single().sku)
        assertEquals("100003",index.search("ipad").first().sku)
        assertEquals("100003",index.search("100003").single().sku)
        assertTrue(index.search("不存在的型号").isEmpty())
        assertEquals(listing,index.search(" "))
    }

    @Test fun previewDecodeBudgetUsesBoundedPowerOfTwoSampling() {
        assertEquals(1,previewSampleSize(1920,1080,2400,2_400_000))
        assertEquals(4,previewSampleSize(4000,3000,2400,2_400_000))
        for ((width,height) in listOf(1080 to 2400,1 to 16000,16000 to 1,2000 to 6000,3000 to 4000)) {
            val sample=previewSampleSize(width,height,900,700_000)!!
            assertTrue((sample and (sample-1))==0)
            val w=(width+sample-1)/sample;val h=(height+sample-1)/sample
            assertTrue(w<=900 && h<=900 && w.toLong()*h<=700_000)
        }
        assertNull(previewSampleSize(100000,100000,2400,2_400_000))
        assertNull(previewSampleSize(0,200,2400,2_400_000))
        assertNull(previewSampleSize(5000,5000,2400,2_400_000))
    }

    @Test fun previewLetterboxCroppedCoordinatesAndNestedHitsAreExact() {
        val full=previewCrop(1000,2000,null,false)
        val layout=fittedPreview(300,300,full)!!
        assertEquals(75,layout.left)
        assertNull(layout.mapTap(50f,150f))
        assertNull(layout.mapTap(Float.NaN,150f))
        val center=layout.mapTap(150f,150f)!!
        assertEquals(.5,center.first,.00001)
        assertEquals(.5,center.second,.00001)
        val line=listOf(.42,.49,.58,.51)
        val crop=previewCrop(1001,2003,line,true)
        val fitted=fittedPreview(270,160,crop)!!
        val projected=fitted.project(line)!!
        val hit=fitted.mapTap(projected[0]+projected[2]/2,projected[1]+projected[3]/2)!!
        assertEquals(.5,hit.first,.00001);assertEquals(.5,hit.second,.00001)
        assertNull(fitted.project(listOf(0.0,0.0,.01,.01)))
        val boxes=listOf(listOf(.1,.1,.9,.9),line)
        assertEquals(line,smallestPreviewHit(boxes,hit) { it })
        assertEquals(full,previewCrop(1000,2000,listOf(0.0,Double.NaN,.7,.9),true))
    }

    @Test fun candidateSuccessRequiresANewCurrentResultOfTheSameTask() {
        val before=ShelfImportBaseline("task-a","old",setOf("a"))
        fun outcome(task: String?="task-a",result: String?="new",isCurrent: Boolean=true,
                    run: String?="succeeded",busy: Boolean=false,error: String?=null,ids: Set<String> = setOf("a","b")) =
            shelfImportOutcome(before,busy,task,result,isCurrent,run,error,ids)
        assertEquals(ShelfImportOutcome.Added,outcome())
        assertEquals(ShelfImportOutcome.Pending,outcome(busy=true))
        assertEquals(ShelfImportOutcome.Error,outcome(error="网络异常"))
        assertEquals(ShelfImportOutcome.ContextChanged,outcome(task="task-b"))
        assertEquals(ShelfImportOutcome.Unverified,outcome(isCurrent=false))
        assertEquals(ShelfImportOutcome.Unverified,outcome(run="failed"))
        assertEquals(ShelfImportOutcome.NeedsConfirmation,outcome(run="needs_confirmation",isCurrent=false))
        assertEquals(ShelfImportOutcome.Unchanged,outcome(result="old"))
        assertEquals(ShelfImportOutcome.Unchanged,outcome(ids=setOf("a")))
        assertEquals(ShelfImportOutcome.Added,shelfImportOutcome(ShelfImportBaseline(null,null,emptySet()),
            false,"fresh","fresh-result",true,"succeeded",null,setOf("new")))
    }

    @Test fun retailerImagesRejectCredentialHostTraversalAndUnrelatedCoverUrls() {
        assertTrue(isOfficialShelfImage("https://img11.360buyimg.com/n7/s80x80_jfs/pic.jpg"))
        assertFalse(isOfficialShelfImage("https://img11.360buyimg.com.evil.invalid/n7/pic.jpg"))
        assertFalse(isOfficialShelfImage("https://user@img11.360buyimg.com/n7/pic.jpg"))
        assertFalse(isOfficialShelfImage("https://img11.360buyimg.com/n7/../pic.jpg"))
        assertFalse(isOfficialShelfImage("http://img11.360buyimg.com/n7/pic.jpg"))
        assertFalse(isOfficialShelfImage("https://img11.360buyimg.com/n7/pic.jpg?redirect=1"))
        assertFalse(isOfficialShelfImage("https://i0.hdslb.com/bfs/archive/cover.jpg"))
    }

    @Test fun emptyFeedAndNonMatchingSearchHaveDifferentMeaning() {
        assertTrue(shelfEmptyMessage("",false).contains("暂无可用商品"))
        assertTrue(shelfEmptyMessage("",false).contains("手动导入"))
        assertTrue(shelfEmptyMessage(" ",true).contains("所选品类"))
        assertTrue(shelfEmptyMessage("iPhone",false).contains("暂无匹配"))
        assertFalse(shelfEmptyMessage("iPhone",false).contains("暂无可用商品"))
    }

    @Test fun narrowOrEnlargedTextUsesOneColumnAndScrollableTabs() {
        assertEquals(156,shelfMinCardWidth(1f))
        assertEquals(312,shelfMinCardWidth(2f))
        assertEquals(156,shelfMinCardWidth(Float.NaN))
        assertTrue(useScrollingResultTabs(320f,1f))
        assertTrue(useScrollingResultTabs(400f,1.5f))
        assertFalse(useScrollingResultTabs(400f,1f))
        assertEquals(6,reviewDiscoveryCategories.size)
        assertTrue("智能手表" in reviewDiscoveryCategories)
        assertEquals(0,normalizedResultTab(false,4,true))
        assertEquals(4,normalizedResultTab(true,4,true))
        assertEquals(0,normalizedResultTab(true,4,false))
    }
}
