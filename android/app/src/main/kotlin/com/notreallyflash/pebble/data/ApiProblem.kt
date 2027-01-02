package com.notreallyflash.pebble.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** The answer to a request: what was asked for, or why not. */
sealed interface Outcome<out T> {
    data class Done<T>(val value: T) : Outcome<T>

    data class Refused(val problem: ApiProblem) : Outcome<Nothing>
}

/**
 * Why a request did not succeed. A refusal by the server is a problem-details document
 * (`urn:pebble:problem:<slug>`); the app branches on [slug] and shows [detail], which the
 * server writes for the user. [members] holds the extra members a problem type carries, such
 * as `opening_date`.
 */
data class ApiProblem(
    val kind: Kind,
    val status: Int? = null,
    val slug: String? = null,
    val title: String? = null,
    val detail: String? = null,
    val members: Map<String, String> = emptyMap(),
    val issues: List<Issue> = emptyList(),
) {
    enum class Kind {
        /** No answer arrived. The request may or may not have been carried out. */
        NETWORK,

        /** The session is missing, expired or revoked. */
        SIGNED_OUT,

        /** The server refused the request and wrote nothing. */
        REFUSED,

        /** The server failed. The request may or may not have been carried out. */
        SERVER,
    }

    /** One invalid input of a `validation-error`: the field it names and why it failed. */
    data class Issue(val field: String?, val message: String)

    /** True when sending the same request again, with the same key, is the right next step. */
    val outcomeUnknown: Boolean get() = kind == Kind.NETWORK || kind == Kind.SERVER

    /** The sentence to show when no field-specific message applies. */
    fun message(fallback: String): String = when (kind) {
        Kind.NETWORK -> "Could not reach Pebble. Check your connection and try again."
        Kind.SERVER -> "Something went wrong on our side. Try again in a moment."
        else -> detail ?: title ?: fallback
    }

    companion object {
        const val TYPE_PREFIX = "urn:pebble:problem:"
        private val KNOWN = setOf("type", "title", "status", "detail", "errors")

        fun network(): ApiProblem = ApiProblem(Kind.NETWORK)

        /** Reads a refusal from the status and the response body, which may be anything. */
        fun fromResponse(status: Int, body: String?): ApiProblem {
            // Only a 4xx is the server saying no. Anything else that is not a success (a
            // 5xx, or a 1xx or 3xx the API never sends) leaves the outcome unknown.
            val kind = when (status) {
                401 -> Kind.SIGNED_OUT
                in 400..499 -> Kind.REFUSED
                else -> Kind.SERVER
            }
            val document = body?.let(::parse) ?: return ApiProblem(kind, status)
            return ApiProblem(
                kind = kind,
                status = status,
                slug = text(document["type"])?.removePrefix(TYPE_PREFIX),
                title = text(document["title"]),
                detail = text(document["detail"]),
                members = document.filterKeys { it !in KNOWN }
                    .mapNotNull { (name, value) -> text(value)?.let { name to it } }
                    .toMap(),
                issues = (document["errors"] as? JsonArray).orEmpty().mapNotNull(::issue),
            )
        }

        private fun parse(body: String): JsonObject? =
            try {
                Json.parseToJsonElement(body) as? JsonObject
            } catch (_: IllegalArgumentException) {
                null
            }

        private fun text(element: JsonElement?): String? =
            (element as? JsonPrimitive)?.takeUnless { it is JsonNull }?.content

        private fun issue(element: JsonElement): Issue? {
            val entry = element as? JsonObject ?: return null
            val message = text(entry["message"]) ?: return null
            val location = (entry["location"] as? JsonArray).orEmpty().mapNotNull(::text)
            return Issue(field = location.lastOrNull(), message = message)
        }
    }
}
