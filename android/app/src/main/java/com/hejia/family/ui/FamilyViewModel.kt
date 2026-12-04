package com.hejia.family.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.hejia.family.data.ChatMessage
import com.hejia.family.data.FamilyApi
import com.hejia.family.data.FamilyHomeData
import com.hejia.family.data.SessionStore
import com.hejia.family.data.UnauthorizedException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

enum class MainTab(val label: String) {
    HOME("首页"),
    CHAT("问小家"),
    HEALTH("健康"),
    PROFILE("我的")
}

data class FamilyUiState(
    val isLoggedIn: Boolean = false,
    val serverUrl: String = SessionStore.DEFAULT_SERVER_URL,
    val userName: String = "",
    val username: String = "",
    val userRole: String = "member",
    val activeTab: MainTab = MainTab.HOME,
    val isAuthBusy: Boolean = false,
    val isRefreshing: Boolean = false,
    val isSendingChat: Boolean = false,
    val authError: String? = null,
    val snackbarMessage: String? = null,
    val home: FamilyHomeData? = null,
    val chatMessages: List<ChatMessage> = emptyList(),
    val selectedProfileId: Int? = null
)

class FamilyViewModel(application: Application) : AndroidViewModel(application) {
    private val store = SessionStore(application.applicationContext)
    private val api = FamilyApi(store)

    private val _uiState = MutableStateFlow(
        FamilyUiState(
            isLoggedIn = store.isLoggedIn,
            serverUrl = store.serverUrl,
            userName = store.userName,
            username = store.username,
            userRole = store.userRole
        )
    )
    val uiState: StateFlow<FamilyUiState> = _uiState.asStateFlow()

    init {
        if (store.isLoggedIn) {
            refreshHome()
        }
    }

    fun selectTab(tab: MainTab) {
        _uiState.update { it.copy(activeTab = tab) }
    }

    fun selectProfile(profileId: Int) {
        _uiState.update { it.copy(selectedProfileId = profileId) }
    }

    fun consumeSnackbar() {
        _uiState.update { it.copy(snackbarMessage = null) }
    }

    fun clearAuthError() {
        _uiState.update { it.copy(authError = null) }
    }

    fun showToast(msg: String) {
        _uiState.update { it.copy(snackbarMessage = msg) }
    }

    fun updateServerUrl(url: String) {
        store.serverUrl = url
        _uiState.update { it.copy(serverUrl = store.serverUrl) }
    }

    fun joinByInvite(inviteCode: String, username: String, displayName: String, password: String) {
        viewModelScope.launch {
            _uiState.update { it.copy(isAuthBusy = true, authError = null) }
            runCatching {
                api.joinByInvite(inviteCode, username, displayName, password)
            }.onSuccess { auth ->
                store.saveAuth(auth)
                _uiState.update {
                    it.copy(
                        isAuthBusy = false,
                        isLoggedIn = true,
                        userName = auth.user.name,
                        username = auth.user.username,
                        userRole = auth.user.role,
                        activeTab = MainTab.HOME,
                        snackbarMessage = "注册成功，欢迎回家，${auth.user.name}！"
                    )
                }
                refreshHome()
            }.onFailure { err ->
                _uiState.update { it.copy(isAuthBusy = false, authError = err.message ?: "注册失败") }
            }
        }
    }

    fun login(username: String, password: String) {
        viewModelScope.launch {
            _uiState.update { it.copy(isAuthBusy = true, authError = null) }
            runCatching {
                api.login(username, password)
            }.onSuccess { auth ->
                store.saveAuth(auth)
                _uiState.update {
                    it.copy(
                        isAuthBusy = false,
                        isLoggedIn = true,
                        userName = auth.user.name,
                        username = auth.user.username,
                        userRole = auth.user.role,
                        activeTab = MainTab.HOME,
                        snackbarMessage = "欢迎回来，${auth.user.name}！"
                    )
                }
                refreshHome()
            }.onFailure { err ->
                _uiState.update { it.copy(isAuthBusy = false, authError = err.message ?: "登录失败") }
            }
        }
    }

    fun logout(reason: String? = null) {
        store.clearSession()
        _uiState.update {
            FamilyUiState(
                isLoggedIn = false,
                serverUrl = store.serverUrl,
                authError = reason
            )
        }
    }

    fun refreshHome(silent: Boolean = false) {
        viewModelScope.launch {
            if (!silent) _uiState.update { it.copy(isRefreshing = true) }
            runCatching { api.fetchHome() }
                .onSuccess { data ->
                    _uiState.update { prev ->
                        val pickedProfile = prev.selectedProfileId?.takeIf { id ->
                            data.profiles.any { it.id == id }
                        } ?: data.profiles.firstOrNull { it.relation == "child" }?.id
                            ?: data.profiles.firstOrNull()?.id
                        prev.copy(
                            isRefreshing = false,
                            home = data,
                            userName = data.user.name,
                            username = data.user.username.ifBlank { prev.username },
                            userRole = data.user.role,
                            chatMessages = data.chatHistory,
                            selectedProfileId = pickedProfile
                        )
                    }
                }
                .onFailure { err -> handleNetworkError(err) }
        }
    }

    fun addTodo(title: String, dueAt: String = "", note: String = "") {
        if (title.isBlank()) return
        viewModelScope.launch {
            runCatching { api.addTodo(title, dueAt, note) }
                .onSuccess {
                    _uiState.update { it.copy(snackbarMessage = "已添加家庭待办") }
                    refreshHome(silent = true)
                }
                .onFailure { handleNetworkError(it) }
        }
    }

    fun toggleTodo(id: Int, done: Boolean) {
        viewModelScope.launch {
            runCatching { api.toggleTodo(id, done) }
                .onSuccess { refreshHome(silent = true) }
                .onFailure { handleNetworkError(it) }
        }
    }

    fun deleteTodo(id: Int) {
        viewModelScope.launch {
            runCatching { api.deleteTodo(id) }
                .onSuccess {
                    _uiState.update { it.copy(snackbarMessage = "已删除该条待办") }
                    refreshHome(silent = true)
                }
                .onFailure { handleNetworkError(it) }
        }
    }

    fun addGrocery(name: String) {
        if (name.isBlank()) return
        viewModelScope.launch {
            runCatching { api.addGrocery(name) }
                .onSuccess {
                    _uiState.update { it.copy(snackbarMessage = "已加入家庭菜篮子") }
                    refreshHome(silent = true)
                }
                .onFailure { handleNetworkError(it) }
        }
    }

    fun toggleGrocery(id: Int, bought: Boolean) {
        viewModelScope.launch {
            runCatching { api.toggleGrocery(id, bought) }
                .onSuccess { refreshHome(silent = true) }
                .onFailure { handleNetworkError(it) }
        }
    }

    fun deleteGrocery(id: Int) {
        viewModelScope.launch {
            runCatching { api.deleteGrocery(id) }
                .onSuccess { refreshHome(silent = true) }
                .onFailure { handleNetworkError(it) }
        }
    }

    fun logHealthEvent(
        profileId: Int,
        kind: String,
        title: String,
        details: String = "",
        nextDueDate: String = "",
        autoRemindHours: Int = 0
    ) {
        if (title.isBlank()) return
        viewModelScope.launch {
            runCatching {
                api.logHealthEvent(
                    profileId = profileId,
                    kind = kind,
                    title = title,
                    details = details,
                    nextDueDate = nextDueDate,
                    autoRemindHours = autoRemindHours
                )
            }.onSuccess {
                val msg = if (autoRemindHours > 0) {
                    "已记录，并设好 ${autoRemindHours} 小时后复测提醒"
                } else {
                    "已记入家庭健康档案"
                }
                _uiState.update { it.copy(snackbarMessage = msg) }
                refreshHome(silent = true)
            }.onFailure { handleNetworkError(it) }
        }
    }

    fun sendChatMessage(text: String, imageBase64: String = "") {
        val trimmed = text.trim()
        if (trimmed.isEmpty() && imageBase64.isEmpty()) return

        val displayMsg = when {
            trimmed.isNotEmpty() && imageBase64.isNotEmpty() -> "[已附图片] $trimmed"
            imageBase64.isNotEmpty() -> "[已发送一张照片，请帮我识别]"
            else -> trimmed
        }
        val nowSec = System.currentTimeMillis() / 1000L
        val optimisticUser = ChatMessage(
            id = -nowSec,
            senderName = _uiState.value.userName.ifBlank { "我" },
            role = "user",
            content = displayMsg,
            createdAt = nowSec
        )
        _uiState.update {
            it.copy(
                isSendingChat = true,
                chatMessages = it.chatMessages + optimisticUser
            )
        }

        viewModelScope.launch {
            runCatching {
                api.sendChat(
                    message = trimmed.ifEmpty { "请帮我看看这张照片的内容，如果是药盒或化验单请重点说明注意事项。" },
                    imageBase64 = imageBase64
                )
            }.onSuccess { reply ->
                val aiMsg = ChatMessage(
                    id = -(System.currentTimeMillis() / 1000L + 1L),
                    senderName = "小家",
                    role = "assistant",
                    content = reply.reply,
                    createdAt = System.currentTimeMillis() / 1000L,
                    actionsTaken = reply.actionsTaken
                )
                _uiState.update {
                    it.copy(
                        isSendingChat = false,
                        chatMessages = it.chatMessages + aiMsg
                    )
                }
                if (reply.actionsTaken.isNotEmpty()) {
                    refreshHome(silent = true)
                }
            }.onFailure { err ->
                _uiState.update { it.copy(isSendingChat = false) }
                handleNetworkError(err)
            }
        }
    }

    private fun handleNetworkError(err: Throwable) {
        if (err is UnauthorizedException) {
            logout(err.message ?: "登录状态已失效，请重新登录")
        } else {
            _uiState.update {
                it.copy(
                    isRefreshing = false,
                    snackbarMessage = err.message ?: "网络开小差了，请稍后再试"
                )
            }
        }
    }
}
