package com.notreallyflash.pebble.ui.home

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.notreallyflash.pebble.api.models.RecentTransaction
import com.notreallyflash.pebble.api.models.WalletList
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.data.Backend
import com.notreallyflash.pebble.data.Outcome
import java.util.UUID
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * The space as the server last reported it. Balances come from the server and are never
 * worked out on the device. After a failed refresh the earlier figures stay on screen,
 * together with the problem, so the user can tell they may be out of date.
 */
data class OverviewState(
    val loading: Boolean = true,
    val problem: ApiProblem? = null,
    val wallets: WalletList? = null,
    val recent: List<RecentTransaction>? = null,
)

/** Wallets, balances and recent transactions of one space: the Home, Activity and Wallets tabs. */
class OverviewViewModel(private val backend: Backend, private val spaceId: UUID) : ViewModel() {
    private val current = MutableStateFlow(OverviewState())
    val state: StateFlow<OverviewState> = current.asStateFlow()

    fun refresh() {
        current.update { it.copy(loading = true) }
        viewModelScope.launch {
            val wallets = async { backend.wallets(spaceId) }
            val recent = async { backend.recentTransactions(spaceId, RECENT_LIMIT) }
            val walletsAnswer = wallets.await()
            val recentAnswer = recent.await()
            current.update { before ->
                before.copy(
                    loading = false,
                    problem = (walletsAnswer as? Outcome.Refused)?.problem
                        ?: (recentAnswer as? Outcome.Refused)?.problem,
                    wallets = (walletsAnswer as? Outcome.Done)?.value ?: before.wallets,
                    recent = (recentAnswer as? Outcome.Done)?.value?.transactions ?: before.recent,
                )
            }
        }
    }

    companion object {
        /** The most the server returns in one page of recent transactions. */
        const val RECENT_LIMIT = 100
    }
}
