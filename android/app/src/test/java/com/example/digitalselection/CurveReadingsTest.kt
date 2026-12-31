package com.example.digitalselection

import com.example.digitalselection.model.Point
import com.example.digitalselection.model.Series
import com.example.digitalselection.model.Basis
import com.example.digitalselection.model.EvidenceRef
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

    @Test fun sourceValuesRoundTripWithoutAxisRounding() {
        for (v in listOf(0.0,1.2345678901234567,-0.00001234567,1e-18,1e18,120.000001,Double.MIN_VALUE,Double.MAX_VALUE)) {
            assertEquals(v,sourcePointText(v).toDouble(),0.0)
        }
        assertEquals("0",sourcePointText(0.0))
        assertEquals("无来源读数",sourcePointText(Double.NaN))
        assertEquals("1.23456789 ms · 来源点",curveReadingText(1.23456789,false,"ms"))
        assertTrue(curveReadingText(1.23456789,true,"ms").contains("曲线估读"))
        assertEquals("无来源读数",curveReadingText(null,false,"ms"))
    }

    @Test fun accessiblePointNavigationUsesExistingCoordinates() {
        val xs=listOf(1.0,3.0,7.0)
        assertEquals(1.0,adjacentCurveX(xs,null,true))
        assertEquals(7.0,adjacentCurveX(xs,null,false))
        assertEquals(3.0,adjacentCurveX(xs,1.0,true))
        assertEquals(1.0,adjacentCurveX(xs,2.0,false))
        assertEquals(3.0,adjacentCurveX(xs,2.0,true))
        assertNull(adjacentCurveX(xs,7.0,true))
        assertNull(adjacentCurveX(xs,1.0,false))
        assertNull(adjacentCurveX(emptyList(),null,true))
    }

    @Test fun sameCandidateCanNotOverwriteDifferentTestRecordsOrCitations() {
        val a=Series("same",dense,Basis(null,listOf(EvidenceRef("A",1))))
        val b=Series("same",dense.map { Point(it.x,it.y?.times(2)) },Basis(null,listOf(EvidenceRef("B",2))))
        val series=listOf(a,b)
        assertFalse(independentSeries(series,"comparable"))
        assertFalse(independentSeries(listOf(a,b.copy(alternativeId="other")),"not_comparable"))
        assertTrue(independentSeries(listOf(a,b.copy(alternativeId="other")),"comparable"))
        assertNotEquals(curveOrdinalLabel(series,0,"同型号"),curveOrdinalLabel(series,1,"同型号"))
        val axis=plotScale(0.0,16.0)
        val first=prepareCurveGeometry(series,listOf(0),plotScale(1.0,5.0),axis,true).single()
        val second=prepareCurveGeometry(series,listOf(1),plotScale(1.0,5.0),axis,true).single()
        assertEquals(0,first.ordinal);assertEquals(1,second.ordinal)
        assertEquals(listOf(2,2),first.segments.map { it.size })
        assertEquals(listOf(2,2),second.segments.map { it.size })
        assertNotEquals(first.segments[0][0].y,second.segments[0][0].y)
        assertEquals(listOf(EvidenceRef("B",2)),series[second.ordinal].basis.refs)
    }

    @Test fun sparseOrInvalidDataNeverCreatesFakeLineSegmentsOrReadings() {
        val series=listOf(Series("a",listOf(Point(1.0,3.0),Point(2.0,null),Point(3.0,8.0)),Basis(null,emptyList())))
        val geometry=prepareCurveGeometry(series,listOf(0),plotScale(1.0,3.0),plotScale(0.0,8.0),true).single()
        assertTrue(geometry.dotsOnly)
        assertEquals(listOf(1,1),geometry.segments.map { it.size })
        assertNull(readCurve(listOf(Point(1.0,Double.NaN)),1.0,true).first)
        val extremes=listOf(Point(1.0,-Double.MAX_VALUE),Point(2.0,Double.MAX_VALUE),Point(3.0,1.0),Point(4.0,2.0))
        val value=readCurve(extremes,1.5,true).first
        assertNotNull(value);assertEquals(0.0,value!!,0.0)
    }

    @Test fun staticGeometryReuseBenchmarkPreservesSelectionAndMissingBreaks() {
        val series=(0..3).map { lane -> Series("a$lane",
            (0 until 120).map { i -> Point(i.toDouble(),if(i%23==7) null else i*(lane+1.0)) },
            Basis(null,listOf(EvidenceRef("ref_$lane",1)))) }
        val visible=series.indices.toList()
        val xs=plotScale(0.0,119.0)
        val ys=plotScale(0.0,480.0)
        val queries=(0 until 1000).map { (it%119)+.5 }
        val fixed=prepareCurveGeometry(series,visible,xs,ys,true)
        assertEquals(4,fixed.size)
        assertTrue(fixed.all { it.segments.size>1 })
        val beforeValues=queries.map { x -> series.map { readCurve(it.points,x,true) } }
        val afterValues=queries.map { x -> fixed.map { readCurve(series[it.ordinal].points,x,true) } }
        assertEquals(beforeValues,afterValues)
        var sink=0.0
        var builds=0
        fun run(cached:Boolean)=measureNanoTime {
            val prepared=if(cached) { builds++;prepareCurveGeometry(series,visible,xs,ys,true) } else null
            for(x in queries) {
                val geometry=prepared ?: kotlin.run { builds++;prepareCurveGeometry(series,visible,xs,ys,true) }
                for (line in geometry) {
                    sink+=(readCurve(series[line.ordinal].points,x,true).first ?: 0.0)+line.segments[0][0].x
                }
            }
        }
        repeat(3){run(false);run(true)}
        val before=mutableListOf<Long>();val after=mutableListOf<Long>()
        builds=0
        repeat(9) { index ->
            if(index%2==0) { before+=run(false);after+=run(true) }
            else { after+=run(true);before+=run(false) }
        }
        println("CURVE_STATIC_GEOMETRY lines=4 points_per_line=120 queries=1000 repeats=9 geometry_builds=${builds} median_before_ns=${before.sorted()[4]} median_after_ns=${after.sorted()[4]} sink=$sink")
        assertEquals(9*(1000+1),builds)
        assertTrue(sink>0)
        // Timing is descriptive, not a device-frame or flaky wall-clock pass gate.
    }
}
