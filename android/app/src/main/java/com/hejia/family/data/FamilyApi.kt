package com.hejia.family.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

class UnauthorizedException(message: String) : IOException(message)
class ApiException(message: String) : IOException(message)

class FamilyApi(private val store: SessionStore) {
    private val jsonMedia = "application/json; charset=utf-8".toMediaType()

    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(90, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .build()

    private fun normalizeUrl(rawUrl: String): String {
        val trimmed = rawUrl.trim().trimEnd('/')
        if (trimmed.isEmpty()) return SessionStore.DEFAULT_SERVER_URL
        return if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            trimmed
        } else {
            "http://$trimmed"
        }
    }

    private suspend fun executeJson(
        method: String,
        path: String,
        body: JSONObject? = null,
        baseUrlOverride: String? = null,
        withAuth: Boolean = true
    ): JSONObject = withContext(Dispatchers.IO) {
        val base = normalizeUrl(baseUrlOverride ?: store.serverUrl)
        val reqBuilder = Request.Builder()
            .url("$base$path")
            .header("Accept", "application/json")
            .header("User-Agent", "HejiaFamilyAndroid/1.0")

        if (withAuth && store.token.isNotBlank()) {
            reqBuilder.header("Authorization", "Bearer ${store.token}")
        }

        val reqBody = body?.toString()?.toRequestBody(jsonMedia)
        when (method.uppercase()) {
            "GET" -> reqBuilder.get()
            "POST" -> reqBuilder.post(reqBody ?: "{}".toRequestBody(jsonMedia))
            "PUT" -> reqBuilder.put(reqBody ?: "{}".toRequestBody(jsonMedia))
            "DELETE" -> if (reqBody != null) reqBuilder.delete(reqBody) else reqBuilder.delete()
            else -> reqBuilder.get()
        }

        try {
            client.newCall(reqBuilder.build()).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                val parsed = runCatching { JSONObject(raw) }.getOrNull()
                if (resp.code == 401) {
                    val detail = parsed?.optString("detail").orEmpty().ifBlank { "登录状态已失效，请重新登录" }
                    throw UnauthorizedException(detail)
                }
                if (!resp.isSuccessful) {
                    val detail = parsed?.optString("detail").orEmpty()
                        .ifBlank { "请求失败（HTTP ${resp.code}）" }
                    throw ApiException(detail)
                }
                parsed ?: JSONObject()
            }
        } catch (e: UnauthorizedException) {
            throw e
        } catch (e: ApiException) {
            throw e
        } catch (e: Exception) {
            throw ApiException("连接服务器失败：${e.localizedMessage ?: "请检查网络或服务器地址"}")
        }
    }

    suspend fun joinByInvite(
        inviteCode: String,
        username: String,
        displayName: String,
        password: String
    ): AuthResult {
        val payload = JSONObject()
            .put("code", inviteCode.trim().uppercase())
            .put("username", username.trim().lowercase())
            .put("name", displayName.trim())
            .put("password", password)
        val res = executeJson("POST", "/api/family/join", payload, withAuth = false)
        return parseAuth(res)
    }

    suspend fun login(
        username: String,
        password: String
    ): AuthResult {
        val payload = JSONObject()
            .put("username", username.trim())
            .put("password", password)
        val res = executeJson("POST", "/api/family/login", payload, withAuth = false)
        return parseAuth(res)
    }

    suspend fun fetchHome(): FamilyHomeData {
        val res = executeJson("GET", "/api/family/home")
        val userObj = res.optJSONObject("user") ?: JSONObject()
        val user = FamilyUser(
            id = userObj.optInt("id", store.userId),
            name = userObj.optString("name", store.userName),
            username = userObj.optString("username", store.username),
            role = userObj.optString("role", store.userRole)
        )

        val members = parseArray(res.optJSONArray("members")) { o ->
            FamilyUser(
                id = o.optInt("id"),
                name = o.optString("name"),
                username = o.optString("username"),
                role = o.optString("role", "member")
            )
        }

        val profiles = parseArray(res.optJSONArray("profiles")) { o ->
            HealthProfile(
                id = o.optInt("id"),
                name = o.optString("name"),
                relation = o.optString("relation"),
                birthDate = o.optString("birth_date"),
                ageLabel = o.optString("age_label"),
                allergies = o.optString("allergies"),
                bloodType = o.optString("blood_type"),
                hospital = o.optString("hospital"),
                notes = o.optString("notes")
            )
        }

        val healthEvents = parseArray(res.optJSONArray("health_events")) { parseHealthEvent(it) }
        val upcomingHealth = parseArray(res.optJSONArray("upcoming_health")) { parseHealthEvent(it) }

        val todos = parseArray(res.optJSONArray("todos")) { o ->
            FamilyTodo(
                id = o.optInt("id"),
                title = o.optString("title"),
                note = o.optString("note"),
                dueAt = o.optLong("due_at"),
                dueLabel = o.optString("due_label"),
                priority = o.optString("priority", "normal"),
                status = o.optString("status", "pending"),
                overdue = o.optBoolean("overdue", false)
            )
        }

        val groceries = parseArray(res.optJSONArray("groceries")) { o ->
            GroceryItem(
                id = o.optInt("id"),
                name = o.optString("name"),
                category = o.optString("category", "日用"),
                bought = o.optBoolean("bought", false),
                addedBy = o.optString("added_by")
            )
        }

        val chatHistory = parseArray(res.optJSONArray("chat_history")) { o ->
            ChatMessage(
                id = o.optLong("id"),
                senderName = o.optString("sender_name"),
                role = o.optString("role", "assistant"),
                content = o.optString("content"),
                createdAt = o.optLong("created_at")
            )
        }

        return FamilyHomeData(
            user = user,
            members = members,
            profiles = profiles,
            healthEvents = healthEvents,
            upcomingHealth = upcomingHealth,
            todos = todos,
            groceries = groceries,
            chatHistory = chatHistory
        )
    }

    suspend fun addTodo(title: String, dueAt: String = "", note: String = "", priority: String = "normal") {
        val payload = JSONObject()
            .put("title", title.trim())
            .put("due_at", dueAt.trim())
            .put("note", note.trim())
            .put("priority", priority)
        executeJson("POST", "/api/family/todos", payload)
    }

    suspend fun toggleTodo(id: Int, done: Boolean) {
        val payload = JSONObject().put("done", done)
        executeJson("PUT", "/api/family/todos/$id/toggle", payload)
    }

    suspend fun deleteTodo(id: Int) {
        executeJson("DELETE", "/api/family/todos/$id")
    }

    suspend fun addGrocery(name: String, category: String = "日用") {
        val payload = JSONObject()
            .put("name", name.trim())
            .put("category", category)
        executeJson("POST", "/api/family/groceries", payload)
    }

    suspend fun toggleGrocery(id: Int, bought: Boolean) {
        val payload = JSONObject().put("bought", bought)
        executeJson("PUT", "/api/family/groceries/$id/toggle", payload)
    }

    suspend fun deleteGrocery(id: Int) {
        executeJson("DELETE", "/api/family/groceries/$id")
    }

    suspend fun logHealthEvent(
        profileId: Int,
        kind: String,
        title: String,
        details: String = "",
        nextDueDate: String = "",
        autoRemindHours: Int = 0
    ) {
        val payload = JSONObject()
            .put("profile_id", profileId)
            .put("kind", kind)
            .put("title", title.trim())
            .put("details", details.trim())
            .put("next_due_date", nextDueDate.trim())
            .put("auto_remind_hours", autoRemindHours)
        executeJson("POST", "/api/family/health/events", payload)
    }

    suspend fun sendChat(
        message: String,
        imageBase64: String = "",
        imageMime: String = "image/jpeg"
    ): ChatReply {
        val payload = JSONObject()
            .put("message", message.trim())
            .put("image_base64", imageBase64)
            .put("image_mime", imageMime)
        val res = executeJson("POST", "/api/family/chat", payload)
        val actions = mutableListOf<String>()
        val arr = res.optJSONArray("actions_taken")
        if (arr != null) {
            for (i in 0 until arr.length()) {
                val s = arr.optString(i)
                if (s.isNotBlank()) actions.add(s)
            }
        }
        return ChatReply(
            reply = res.optString("reply"),
            actionsTaken = actions
        )
    }

    private fun parseAuth(res: JSONObject): AuthResult {
        val token = res.optString("token")
        val u = res.optJSONObject("user") ?: JSONObject()
        if (token.isBlank()) throw ApiException("服务器未返回有效凭证")
        return AuthResult(
            token = token,
            user = FamilyUser(
                id = u.optInt("id"),
                name = u.optString("name"),
                username = u.optString("username"),
                role = u.optString("role", "member")
            )
        )
    }

    private fun parseHealthEvent(o: JSONObject): HealthEvent = HealthEvent(
        id = o.optInt("id"),
        profileId = o.optInt("profile_id"),
        profileName = o.optString("profile_name"),
        kind = o.optString("kind", "checkup"),
        title = o.optString("title"),
        eventDate = o.optString("event_date"),
        details = o.optString("details"),
        nextDueDate = o.optString("next_due_date")
    )

    private inline fun <T> parseArray(arr: JSONArray?, mapper: (JSONObject) -> T): List<T> {
        if (arr == null) return emptyList()
        val out = ArrayList<T>(arr.length())
        for (i in 0 until arr.length()) {
            val obj = arr.optJSONObject(i) ?: continue
            out.add(mapper(obj))
        }
        return out
    }
}
