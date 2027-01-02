package com.notreallyflash.pebble.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import com.notreallyflash.pebble.AppContainer
import com.notreallyflash.pebble.api.models.SpaceView
import com.notreallyflash.pebble.ui.activity.ActivityScreen
import com.notreallyflash.pebble.ui.components.ButtonVariant
import com.notreallyflash.pebble.ui.components.Destination
import com.notreallyflash.pebble.ui.components.LoadingBlock
import com.notreallyflash.pebble.ui.components.Notice
import com.notreallyflash.pebble.ui.components.PebbleBottomNavigation
import com.notreallyflash.pebble.ui.components.PebbleButton
import com.notreallyflash.pebble.ui.components.ProblemBlock
import com.notreallyflash.pebble.ui.components.Status
import com.notreallyflash.pebble.ui.entry.EntryScreen
import com.notreallyflash.pebble.ui.entry.EntryViewModel
import com.notreallyflash.pebble.ui.home.HomeScreen
import com.notreallyflash.pebble.ui.home.OverviewViewModel
import com.notreallyflash.pebble.ui.home.spaceLabel
import com.notreallyflash.pebble.ui.setup.SetupScreen
import com.notreallyflash.pebble.ui.setup.SetupViewModel
import com.notreallyflash.pebble.ui.signin.SignInScreen
import com.notreallyflash.pebble.ui.signin.SignInViewModel
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.wallets.CreateWalletScreen
import com.notreallyflash.pebble.ui.wallets.CreateWalletViewModel
import com.notreallyflash.pebble.ui.wallets.WalletsScreen

private object Routes {
    const val HOME = "home"
    const val ACTIVITY = "activity"
    const val WALLETS = "wallets"
    const val ADD_WALLET = "wallets/new"
    const val ADD_TRANSACTION = "transactions/new"
}

/** A view model built by hand from the container; [key] keeps one per space. */
@Composable
private inline fun <reified VM : ViewModel> pebbleViewModel(key: String? = null, crossinline create: () -> VM): VM =
    viewModel(key = key, factory = viewModelFactory { initializer { create() } })

/** The whole app: the session decides which part of it is on screen. */
@Composable
fun PebbleApp(container: AppContainer) {
    val session: SessionViewModel = pebbleViewModel { SessionViewModel(container) }
    val state by session.state.collectAsStateWithLifecycle()
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(PebbleColors.SurfaceCanvas)
            .safeDrawingPadding(),
    ) {
        when (val current = state) {
            SessionState.Starting -> LoadingBlock(Modifier.padding(top = PebbleDimens.Space24))
            SessionState.SignedOut -> {
                val viewModel: SignInViewModel = pebbleViewModel { SignInViewModel(container.backend) }
                SignInScreen(viewModel, onSignedIn = session::refresh)
            }
            is SessionState.Unreachable -> Column(
                modifier = Modifier.padding(PebbleDimens.Space20),
                verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space16),
            ) {
                ProblemBlock(current.problem, onRetry = session::refresh)
                PebbleButton("Sign out", onClick = session::signOut, variant = ButtonVariant.Tertiary)
            }
            SessionState.NeedsSpace -> {
                val viewModel: SetupViewModel = pebbleViewModel { SetupViewModel(container.backend) }
                SetupScreen(viewModel, onOpened = session::refresh, onSignOut = session::signOut)
            }
            is SessionState.Ready -> Finance(container, current.space, current.displayName, session::signOut)
        }
    }
}

/** The finance screens of one space: three tabs, and the two forms that open over them. */
@Composable
private fun Finance(container: AppContainer, space: SpaceView, displayName: String?, onSignOut: () -> Unit) {
    val navigation = rememberNavController()
    val overview: OverviewViewModel =
        pebbleViewModel(key = "overview-${space.id}") { OverviewViewModel(container.backend, space.id) }
    val overviewState by overview.state.collectAsStateWithLifecycle()
    val flash by container.flash.collectAsStateWithLifecycle()
    val entry by navigation.currentBackStackEntryAsState()
    val route = entry?.destination?.route
    val tab = when (route) {
        Routes.HOME -> Destination.Home
        Routes.ACTIVITY -> Destination.Activity
        Routes.WALLETS -> Destination.Wallets
        else -> null
    }
    val label = spaceLabel(space)
    val currency = space.primaryCurrency

    // Every time a tab comes on screen, including on the way back from a form, ask the
    // server again: balances are its figures, not the device's.
    LaunchedEffect(tab) {
        if (tab != null) overview.refresh()
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // What the last form did, shown on whichever tab the user came back to.
        val said = flash
        if (tab != null && said != null) {
            Column(
                modifier = Modifier.padding(horizontal = PebbleDimens.Space20).padding(top = PebbleDimens.Space12),
                verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space8),
            ) {
                Notice(Status.Success, said.message, onDismiss = { container.flash.value = null })
                said.warning?.let { Notice(Status.Warning, it) }
            }
        }
        NavHost(navController = navigation, startDestination = Routes.HOME, modifier = Modifier.weight(1f)) {
            composable(Routes.HOME) {
                HomeScreen(
                    space = space,
                    displayName = displayName,
                    state = overviewState,
                    onRetry = overview::refresh,
                    onAddTransaction = { navigation.openForm(Routes.ADD_TRANSACTION, container) },
                    onAddWallet = { navigation.openForm(Routes.ADD_WALLET, container) },
                    onSeeAll = { navigation.openTab(Routes.ACTIVITY) },
                    onSignOut = onSignOut,
                )
            }
            composable(Routes.ACTIVITY) {
                ActivityScreen(
                    state = overviewState,
                    onRetry = overview::refresh,
                    onAddTransaction = { navigation.openForm(Routes.ADD_TRANSACTION, container) },
                    onAddWallet = { navigation.openForm(Routes.ADD_WALLET, container) },
                )
            }
            composable(Routes.WALLETS) {
                WalletsScreen(
                    state = overviewState,
                    onRetry = overview::refresh,
                    onAddWallet = { navigation.openForm(Routes.ADD_WALLET, container) },
                )
            }
            composable(Routes.ADD_WALLET) {
                val viewModel: CreateWalletViewModel = pebbleViewModel {
                    CreateWalletViewModel(container.backend, space.id, currency, container.flash)
                }
                CreateWalletScreen(viewModel, label, currency, onClose = { navigation.closeForm() })
            }
            composable(Routes.ADD_TRANSACTION) {
                val viewModel: EntryViewModel = pebbleViewModel {
                    EntryViewModel(container.backend, container.device, space.id, currency, container.flash)
                }
                EntryScreen(viewModel, label, currency, onClose = { navigation.closeForm() })
            }
        }
        if (tab != null) {
            PebbleBottomNavigation(
                current = tab,
                onSelect = { destination ->
                    navigation.openTab(
                        when (destination) {
                            Destination.Home -> Routes.HOME
                            Destination.Activity -> Routes.ACTIVITY
                            Destination.Wallets -> Routes.WALLETS
                        },
                    )
                },
            )
        }
    }
}

/** Switch tab without stacking tabs on each other: Back from any tab leaves from Home. */
private fun NavHostController.openTab(route: String) {
    navigate(route) {
        popUpTo(Routes.HOME)
        launchSingleTop = true
    }
}

/** Open a form. Whatever the last form said has been read by now. */
private fun NavHostController.openForm(route: String, container: AppContainer) {
    container.flash.value = null
    navigate(route) { launchSingleTop = true }
}

/** Leave a form for the tab it was opened from, where the result of saving is shown. */
private fun NavHostController.closeForm() {
    if (!popBackStack()) navigate(Routes.HOME)
}
