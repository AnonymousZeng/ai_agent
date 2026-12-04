package com.hejia.family

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Favorite
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.hejia.family.ui.FamilyViewModel
import com.hejia.family.ui.MainTab
import com.hejia.family.ui.screens.ChatScreen
import com.hejia.family.ui.screens.HealthLogDialog
import com.hejia.family.ui.screens.HealthScreen
import com.hejia.family.ui.screens.HomeScreen
import com.hejia.family.ui.screens.LoginScreen
import com.hejia.family.ui.screens.ProfileScreen
import com.hejia.family.ui.theme.HejiaColors
import com.hejia.family.ui.theme.HejiaFamilyTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            HejiaFamilyTheme {
                HejiaFamilyApp()
            }
        }
    }
}

private data class HealthDialogRequest(
    val profileId: Int?,
    val kind: String,
    val hint: String
)

@Composable
private fun HejiaFamilyApp(vm: FamilyViewModel = viewModel()) {
    val state by vm.uiState.collectAsState()
    val snackbarHostState = remember { SnackbarHostState() }
    var healthDialogReq by remember { mutableStateOf<HealthDialogRequest?>(null) }

    LaunchedEffect(state.snackbarMessage) {
        val msg = state.snackbarMessage
        if (!msg.isNullOrBlank()) {
            snackbarHostState.showSnackbar(msg)
            vm.consumeSnackbar()
        }
    }

    if (!state.isLoggedIn) {
        LoginScreen(
            serverUrl = state.serverUrl,
            isBusy = state.isAuthBusy,
            errorMessage = state.authError,
            onClearError = vm::clearAuthError,
            onUpdateServerUrl = vm::updateServerUrl,
            onJoin = vm::joinByInvite,
            onLogin = vm::login
        )
        return
    }

    Scaffold(
        containerColor = HejiaColors.BgCream,
        snackbarHost = { SnackbarHost(hostState = snackbarHostState) },
        bottomBar = {
            androidx.compose.foundation.layout.Column {
                HorizontalDivider(color = HejiaColors.BorderWarm, thickness = 1.dp)
                NavigationBar(
                    containerColor = HejiaColors.CardWhite,
                    tonalElevation = 0.dp
                ) {
                    val navItems = listOf(
                        Triple(MainTab.HOME, "首页", Icons.Rounded.Home),
                        Triple(MainTab.CHAT, "问小家", Icons.Rounded.AutoAwesome),
                        Triple(MainTab.HEALTH, "健康", Icons.Rounded.Favorite),
                        Triple(MainTab.PROFILE, "我的", Icons.Rounded.Person)
                    )
                    navItems.forEach { (tab, label, icon) ->
                        val selected = state.activeTab == tab
                        NavigationBarItem(
                            selected = selected,
                            onClick = { vm.selectTab(tab) },
                            icon = { Icon(imageVector = icon, contentDescription = label) },
                            label = {
                                Text(
                                    text = label,
                                    fontSize = 11.sp,
                                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal
                                )
                            },
                            colors = NavigationBarItemDefaults.colors(
                                selectedIconColor = HejiaColors.PrimaryDark,
                                selectedTextColor = HejiaColors.PrimaryDark,
                                indicatorColor = HejiaColors.PrimarySoft,
                                unselectedIconColor = HejiaColors.MutedTaupe,
                                unselectedTextColor = HejiaColors.MutedTaupe
                            )
                        )
                    }
                }
            }
        }
    ) { innerPadding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
        ) {
            when (state.activeTab) {
                MainTab.HOME -> HomeScreen(
                    userName = state.userName,
                    isRefreshing = state.isRefreshing,
                    home = state.home,
                    onRefresh = { vm.refreshHome() },
                    onOpenQuickHealthLog = { kind, hint ->
                        val babyId = state.home?.profiles?.firstOrNull { it.relation == "child" }?.id
                            ?: state.home?.profiles?.firstOrNull()?.id
                        if (babyId == null) {
                            vm.showToast("请先对“小家”说一条宝宝记录，或让管理员添加宝宝档案")
                            vm.selectTab(MainTab.CHAT)
                        } else {
                            healthDialogReq = HealthDialogRequest(babyId, kind, hint)
                        }
                    },
                    onJumpToCameraChat = {
                        vm.selectTab(MainTab.CHAT)
                        vm.showToast("点左下角相机图标即可拍药盒或化验单")
                    },
                    onAddTodo = { title, dueAt -> vm.addTodo(title, dueAt) },
                    onToggleTodo = vm::toggleTodo,
                    onDeleteTodo = vm::deleteTodo,
                    onAddGrocery = vm::addGrocery,
                    onToggleGrocery = vm::toggleGrocery,
                    onDeleteGrocery = vm::deleteGrocery
                )

                MainTab.CHAT -> ChatScreen(
                    messages = state.chatMessages,
                    isSending = state.isSendingChat,
                    onSendMessage = vm::sendChatMessage,
                    onShowToast = vm::showToast
                )

                MainTab.HEALTH -> HealthScreen(
                    home = state.home,
                    selectedProfileId = state.selectedProfileId,
                    onSelectProfile = vm::selectProfile,
                    onOpenLogDialog = { profileId ->
                        healthDialogReq = HealthDialogRequest(profileId, "illness", "")
                    }
                )

                MainTab.PROFILE -> ProfileScreen(
                    userName = state.userName,
                    username = state.username,
                    userRole = state.userRole,
                    home = state.home,
                    onRefresh = {
                        vm.refreshHome()
                        vm.showToast("正在同步最新家庭数据…")
                    },
                    onLogout = { vm.logout() }
                )
            }
        }
    }

    val req = healthDialogReq
    if (req != null) {
        val profiles = state.home?.profiles.orEmpty()
        HealthLogDialog(
            profiles = profiles,
            initialProfileId = req.profileId,
            initialKind = req.kind,
            initialTitleHint = req.hint,
            onDismiss = { healthDialogReq = null },
            onConfirm = { profileId, kind, title, details, nextDue, remindHours ->
                healthDialogReq = null
                vm.logHealthEvent(
                    profileId = profileId,
                    kind = kind,
                    title = title,
                    details = details,
                    nextDueDate = nextDue,
                    autoRemindHours = remindHours
                )
            }
        )
    }
}
