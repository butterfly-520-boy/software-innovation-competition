package com.example.digitalselection.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.digitalselection.data.HttpShoppingApi
import kotlinx.coroutines.cancelChildren

class AnalysisViewModel : ViewModel() {
    private var address = ""
    private var session = ""
    private var current: AnalysisCoordinator? = null
    private var mode = false

    fun coordinator(baseUrl: String, sessionId: String, live: Boolean = false): AnalysisCoordinator {
        if (current == null || address != baseUrl || session != sessionId || mode != live) {
            // Changing the service cancels all requests to the previous service.
            viewModelScope.coroutineContext.cancelChildren()
            current = AnalysisCoordinator(HttpShoppingApi(baseUrl, sessionId, live), viewModelScope)
            address = baseUrl; session = sessionId; mode = live
        }
        return current!!
    }
}
