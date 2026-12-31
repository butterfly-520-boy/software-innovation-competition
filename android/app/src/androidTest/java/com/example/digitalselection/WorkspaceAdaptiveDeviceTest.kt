package com.example.digitalselection

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.example.digitalselection.ui.WorkspacePage
import com.example.digitalselection.ui.WorkspaceNavBar
import com.example.digitalselection.ui.WorkspaceResultTabs
import org.junit.Rule
import org.junit.Test

/** Prepared device acceptance: narrow viewport + enlarged font, no real accounts or network. */
class WorkspaceAdaptiveDeviceTest {
    @get:Rule val compose=createComposeRule()
    @Test fun navigationAndEvidenceTabRemainSelectableAtTwoTimesFontScale() {
        compose.setContent {
            val currentDensity=LocalDensity.current.density
            var page by remember { mutableStateOf(WorkspacePage.Shop) }
            var tab by remember { mutableIntStateOf(0) }
            CompositionLocalProvider(LocalDensity provides Density(currentDensity,2f)) {
                MaterialTheme {
                    Column(Modifier.width(300.dp)) {
                        WorkspaceNavBar(page) { page=it }
                        WorkspaceResultTabs(true,tab) { tab=it }
                    }
                }
            }
        }
        compose.onNodeWithTag("workspace_shop").assertIsSelected()
        compose.onNodeWithTag("workspace_reviews").performClick().assertIsSelected()
        compose.onNodeWithTag("workspace_compare").performClick().assertIsSelected()
        compose.onNodeWithTag("result_tab_0").assertIsSelected()
        compose.onNodeWithTag("result_tab_2").performScrollTo().performClick().assertIsSelected()
    }
}
