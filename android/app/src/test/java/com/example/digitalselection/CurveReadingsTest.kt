package com.example.digitalselection

import com.example.digitalselection.model.Point
import com.example.digitalselection.ui.*
import org.junit.Assert.*
import org.junit.Test
import kotlin.system.measureNanoTime

class CurveReadingsTest {
    private val dense = listOf(Point(1.0,2.0),Point(2.0,4.0),Point(3.0,null),Point(4.0,0.0),Point(5.0,8.0))
    @Test fun exactZeroMissingAndEdgesStayDistinct() {
        assertEquals(0.0 to false,readCurve(dense,4.0,true))
        for (x in listOf(0.0,3.0,5.1,Double.NaN)) assertEquals(null to false,readCurve(dense,x,true))
        assertEquals(2.0 to false,readCurve(dense,1.0,true))
    }
    @Test fun estimatesCannotBridgeAMissingRunOrAppearInTheTable() {
        assertEquals(3.0 to true,readCurve(dense,1.5,true))
        for (x in listOf(2.5,3.5)) assertEquals(null to false,readCurve(dense,x,true))
        assertEquals(null to false,readCurve(dense,1.5,false))
        assertEquals(null to false,readCurve(dense.take(2),1.5,true))
    }
    @Test fun accessiblePaginationNeverDropsOrDuplicatesSourceCoordinates() {
        val xs=(1..121).map(Int::toDouble)
        assertEquals(xs,(0..20).flatMap { curvePage(xs,it) })
        assertEquals(listOf(121.0),curvePage(xs,Int.MAX_VALUE))
        assertEquals(xs.take(6),curvePage(xs,-1))
        assertTrue(curvePage(emptyList(),0).isEmpty())
    }
    @Test fun nearestSnapsToSourceWithAStableTieBreak() {
        val xs=listOf(1.0,3.0,6.0)
        assertEquals(1.0, nearestCurveX(xs,2.0)); assertEquals(3.0,nearestCurveX(xs,3.1))
        assertEquals(6.0,nearestCurveX(xs,100.0)); assertNull(nearestCurveX(emptyList(),2.0))
    }
    @Test fun lookupTouchesLogarithmicallyFewPoints() {
        var accesses=0
        val counted=object: AbstractList<Point>() {
            override val size=1024
            override fun get(index:Int):Point { accesses++;return Point(index.toDouble(),index.toDouble()) }
        }
        assertEquals(700.5 to true,readCurve(counted,700.5,true)); assertTrue(accesses in 1..13)
    }
    @Test fun controlledDesktopLookupBenchmarkMatchesReference() {
        val pts=(0 until 120).map { Point(it.toDouble(),if(it==73) null else it*2.0) }
        val queries=(0 until 1000).map { (it%119) + .5 }
        fun reference(x:Double):Double? {
            pts.firstOrNull { it.x==x }?.let { return it.y }
            val (a,b)=pts.zipWithNext().firstOrNull { (a,b)->x>a.x && x<b.x } ?: return null
            return a.y?.let { y-> b.y?.let { z->y+(z-y)*(x-a.x)/(b.x-a.x) } }
        }
        queries.forEach { assertEquals(reference(it),readCurve(pts,it,true).first) }
        var sink=0.0
        fun run(binary:Boolean)=measureNanoTime {
            for(x in queries) sink+= (if(binary) readCurve(pts,x,true).first else reference(x)) ?: 0.0
        }
        repeat(3){run(false);run(true)}
        val before=ArrayList<Long>();val after=ArrayList<Long>()
        repeat(9){if(it%2==0){before+=run(false);after+=run(true)}else{after+=run(true);before+=run(false)}}
        println("CURVE_LOOKUP points=120 queries=1000 repeats=9 median_before_ns="+before.sorted()[4]+
                " median_after_ns="+after.sorted()[4]+" sink="+sink)
        assertTrue(sink>0)
    }
}
