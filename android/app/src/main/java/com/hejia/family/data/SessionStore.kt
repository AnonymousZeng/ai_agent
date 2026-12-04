package com.hejia.family.data

import android.content.Context

class SessionStore(context: Context) {
    private val prefs = context.getSharedPreferences("hejia_family_session", Context.MODE_PRIVATE)

    companion object {
        const val DEFAULT_SERVER_URL = "http://120.53.118.246:8769"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_TOKEN = "token"
        private const val KEY_USER_ID = "user_id"
        private const val KEY_USER_NAME = "user_name"
        private const val KEY_USERNAME = "username"
        private const val KEY_USER_ROLE = "user_role"
    }

    var serverUrl: String
        get() = prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL)?.trim()?.trimEnd('/')
            ?.ifEmpty { DEFAULT_SERVER_URL } ?: DEFAULT_SERVER_URL
        set(value) {
            val cleaned = value.trim().trimEnd('/').ifEmpty { DEFAULT_SERVER_URL }
            prefs.edit().putString(KEY_SERVER_URL, cleaned).apply()
        }

    var token: String
        get() = prefs.getString(KEY_TOKEN, "") ?: ""
        set(value) {
            prefs.edit().putString(KEY_TOKEN, value).apply()
        }

    var userId: Int
        get() = prefs.getInt(KEY_USER_ID, 0)
        set(value) {
            prefs.edit().putInt(KEY_USER_ID, value).apply()
        }

    var userName: String
        get() = prefs.getString(KEY_USER_NAME, "") ?: ""
        set(value) {
            prefs.edit().putString(KEY_USER_NAME, value).apply()
        }

    var username: String
        get() = prefs.getString(KEY_USERNAME, "") ?: ""
        set(value) {
            prefs.edit().putString(KEY_USERNAME, value).apply()
        }

    var userRole: String
        get() = prefs.getString(KEY_USER_ROLE, "member") ?: "member"
        set(value) {
            prefs.edit().putString(KEY_USER_ROLE, value).apply()
        }

    val isLoggedIn: Boolean
        get() = token.isNotBlank() && userName.isNotBlank()

    fun saveAuth(auth: AuthResult) {
        prefs.edit()
            .putString(KEY_TOKEN, auth.token)
            .putInt(KEY_USER_ID, auth.user.id)
            .putString(KEY_USER_NAME, auth.user.name)
            .putString(KEY_USERNAME, auth.user.username)
            .putString(KEY_USER_ROLE, auth.user.role)
            .apply()
    }

    fun clearSession() {
        prefs.edit()
            .remove(KEY_TOKEN)
            .remove(KEY_USER_ID)
            .remove(KEY_USER_NAME)
            .remove(KEY_USERNAME)
            .remove(KEY_USER_ROLE)
            .apply()
    }
}
