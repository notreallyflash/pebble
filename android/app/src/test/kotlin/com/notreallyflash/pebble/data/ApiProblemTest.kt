package com.notreallyflash.pebble.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ApiProblemTest {
    @Test
    fun `a refusal is read with its slug, its detail and its extra members`() {
        val problem = ApiProblem.fromResponse(
            409,
            """{"type":"urn:pebble:problem:before-opening-date","title":"Before the wallet's opening date",
               "status":409,"detail":"This wallet opens on 2026-12-01.","opening_date":"2026-12-01"}""",
        )
        assertEquals(ApiProblem.Kind.REFUSED, problem.kind)
        assertEquals("before-opening-date", problem.slug)
        assertEquals("This wallet opens on 2026-12-01.", problem.detail)
        assertEquals(mapOf("opening_date" to "2026-12-01"), problem.members)
        assertEquals("This wallet opens on 2026-12-01.", problem.message("fallback"))
        assertFalse(problem.outcomeUnknown)
    }

    @Test
    fun `a validation error names each field by the end of its location`() {
        val problem = ApiProblem.fromResponse(
            422,
            """{"type":"urn:pebble:problem:validation-error","title":"Invalid request","status":422,
               "detail":"The request is not valid.","errors":[
               {"location":["body","amount"],"message":"Input should be greater than 0"},
               {"location":[],"message":"Something else"}]}""",
        )
        assertEquals("validation-error", problem.slug)
        assertEquals(
            listOf(
                ApiProblem.Issue("amount", "Input should be greater than 0"),
                ApiProblem.Issue(null, "Something else"),
            ),
            problem.issues,
        )
    }

    @Test
    fun `a missing session, a failed server and an unreadable body are told apart`() {
        assertEquals(ApiProblem.Kind.SIGNED_OUT, ApiProblem.fromResponse(401, null).kind)
        val server = ApiProblem.fromResponse(503, "<html>Bad gateway</html>")
        assertEquals(ApiProblem.Kind.SERVER, server.kind)
        assertNull(server.slug)
        assertTrue(server.outcomeUnknown)
        assertTrue(ApiProblem.network().outcomeUnknown)
        assertEquals("fallback", ApiProblem.fromResponse(400, "[1,2]").message("fallback"))
    }

    @Test
    fun `only a 4xx means the server refused and wrote nothing`() {
        for (status in listOf(400, 403, 404, 409, 422, 429)) {
            val problem = ApiProblem.fromResponse(status, null)
            assertEquals(status.toString(), ApiProblem.Kind.REFUSED, problem.kind)
            assertFalse(problem.outcomeUnknown)
        }
        // Not a success and not a refusal: the request may have been carried out, so the
        // app must send it again under the same key, never drop its key.
        for (status in listOf(100, 304, 500, 502, 503, 504, 599)) {
            val problem = ApiProblem.fromResponse(status, null)
            assertEquals(status.toString(), ApiProblem.Kind.SERVER, problem.kind)
            assertTrue(problem.outcomeUnknown)
        }
    }
}
