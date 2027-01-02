package com.notreallyflash.pebble.ui

import com.notreallyflash.pebble.AppContainer
import com.notreallyflash.pebble.Flash
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.data.MemoryDeviceStore
import com.notreallyflash.pebble.data.MemoryTokenStore
import com.notreallyflash.pebble.data.Outcome
import kotlinx.coroutines.flow.MutableSharedFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

class SessionViewModelTest {
    @get:Rule
    val main = MainDispatcherRule()

    private val backend = FakeBackend()
    private val tokens = MemoryTokenStore("token")
    private val device = MemoryDeviceStore()
    private val ended = MutableSharedFlow<Unit>(extraBufferCapacity = 1)
    private val container = AppContainer(backend, tokens, device, ended)

    private fun session() = SessionViewModel(container, io = main.dispatcher)

    @Test
    fun `without a token the app is signed out and asks the server nothing`() {
        tokens.token = null
        backend.spacesAnswer = Outcome.Refused(ApiProblem.network())
        assertEquals(SessionState.SignedOut, session().state.value)
    }

    @Test
    fun `a signed-in account without a personal space is asked for its currency`() {
        assertEquals(SessionState.NeedsSpace, session().state.value)
    }

    @Test
    fun `a signed-in account lands in its personal space, with or without a name`() {
        backend.spacesAnswer = Outcome.Done(listOf(personalSpace()))
        val ready = session().state.value as SessionState.Ready
        assertEquals(SPACE, ready.space.id)
        assertNull("the profile could not be read; the app works without the name", ready.displayName)
    }

    @Test
    fun `a server that cannot be reached is not mistaken for being signed out`() {
        backend.spacesAnswer = Outcome.Refused(ApiProblem.network())
        assertTrue(session().state.value is SessionState.Unreachable)
        assertNotNull(tokens.token)

        backend.spacesAnswer = Outcome.Refused(ApiProblem(ApiProblem.Kind.SIGNED_OUT, status = 401))
        assertEquals(SessionState.SignedOut, session().state.value)
    }

    @Test
    fun `a session the server ended keeps the unsent entry for the same account`() {
        backend.spacesAnswer = Outcome.Done(listOf(personalSpace()))
        val session = session()
        device.saveDraft(SPACE, draft(id(7)))
        device.rememberWallet(SPACE, id(1))
        container.flash.value = Flash("Expense saved.")

        ended.tryEmit(Unit)

        assertEquals(SessionState.SignedOut, session.state.value)
        assertNull(container.flash.value)
        assertEquals(0, backend.signOuts)
        // Back in the same account, the entry and its key are still there.
        session.refresh()
        assertTrue(session.state.value is SessionState.Ready)
        assertEquals(id(7).toString(), device.draft(SPACE)?.requestId)
        assertEquals(id(1), device.lastWallet(SPACE))
    }

    @Test
    fun `another account on the same device sees nothing of the first`() {
        backend.spacesAnswer = Outcome.Done(listOf(personalSpace()))
        val session = session()
        device.saveDraft(SPACE, draft(id(7)))
        device.saveDraft(id(50), draft(id(8)))  // a shared space, when there are some
        ended.tryEmit(Unit)

        backend.spacesAnswer = Outcome.Done(listOf(personalSpace(id(60))))
        session.refresh()

        assertEquals(id(60), (session.state.value as SessionState.Ready).space.id)
        assertNull(device.draft(SPACE))
        assertNull(device.draft(id(50)))
    }

    @Test
    fun `signing out ends the session on the server and forgets the device data`() {
        backend.spacesAnswer = Outcome.Done(listOf(personalSpace()))
        val session = session()
        device.saveDraft(SPACE, draft(id(7)))
        device.rememberWallet(SPACE, id(1))

        session.signOut()

        assertEquals(SessionState.SignedOut, session.state.value)
        assertEquals(1, backend.signOuts)
        assertNull(device.draft(SPACE))
        assertNull(device.lastWallet(SPACE))
    }
}
