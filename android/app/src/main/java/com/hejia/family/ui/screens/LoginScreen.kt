package com.hejia.family.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hejia.family.ui.theme.HejiaColors

private val USERNAME_REGEX = Regex("^[a-zA-Z][a-zA-Z0-9_-]{2,23}$")

@Composable
fun LoginScreen(
    serverUrl: String,
    isBusy: Boolean,
    errorMessage: String?,
    onClearError: () -> Unit,
    onUpdateServerUrl: (String) -> Unit,
    onJoin: (inviteCode: String, username: String, displayName: String, password: String) -> Unit,
    onLogin: (username: String, password: String) -> Unit
) {
    var isJoinMode by remember { mutableStateOf(true) }
    var inviteCode by remember { mutableStateOf("") }
    var username by remember { mutableStateOf("") }
    var displayName by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }

    // 隐藏高级入口：连点顶部图标 5 次才可修改内置服务器地址，普通家人完全无感
    var logoTapCount by remember { mutableIntStateOf(0) }
    var showHiddenServerDialog by remember { mutableStateOf(false) }

    val cleanUsername = username.trim()
    val usernameInvalid = isJoinMode && cleanUsername.isNotEmpty() && !USERNAME_REGEX.matches(cleanUsername)

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(HejiaColors.BgCream)
            .verticalScroll(rememberScrollState())
            .imePadding()
            .padding(horizontal = 24.dp, vertical = 36.dp),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Spacer(Modifier.height(16.dp))

        // 暖杏品牌徽章
        Box(
            modifier = Modifier
                .size(68.dp)
                .clip(RoundedCornerShape(22.dp))
                .background(
                    Brush.linearGradient(
                        listOf(HejiaColors.PrimaryLight, HejiaColors.PrimaryDark)
                    )
                )
                .clickable {
                    logoTapCount += 1
                    if (logoTapCount >= 5) {
                        logoTapCount = 0
                        showHiddenServerDialog = true
                    }
                },
            contentAlignment = Alignment.Center
        ) {
            Icon(
                imageVector = Icons.Rounded.Home,
                contentDescription = "合家",
                tint = Color.White,
                modifier = Modifier.size(36.dp)
            )
        }

        Spacer(Modifier.height(14.dp))
        Text(
            text = "合家 · 家庭版",
            fontSize = 24.sp,
            fontWeight = FontWeight.Bold,
            color = HejiaColors.InkCocoa
        )
        Spacer(Modifier.height(4.dp))
        Text(
            text = "宝宝健康守护 · 共享待办菜篮子 · 暖心小家 AI",
            fontSize = 13.sp,
            color = HejiaColors.MutedTaupe
        )

        Spacer(Modifier.height(28.dp))

        // 白色暖边登录卡片（免填服务器地址，仅需邀请码或英文账号登录）
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(24.dp)),
            shape = RoundedCornerShape(24.dp),
            color = HejiaColors.CardWhite,
            shadowElevation = 2.dp
        ) {
            Column(modifier = Modifier.padding(20.dp)) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(HejiaColors.BgCream)
                        .padding(4.dp)
                ) {
                    ModeTab(
                        label = "邀请码注册",
                        selected = isJoinMode,
                        modifier = Modifier.weight(1f),
                        onClick = {
                            isJoinMode = true
                            onClearError()
                        }
                    )
                    ModeTab(
                        label = "账号密码登录",
                        selected = !isJoinMode,
                        modifier = Modifier.weight(1f),
                        onClick = {
                            isJoinMode = false
                            onClearError()
                        }
                    )
                }

                Spacer(Modifier.height(18.dp))

                if (isJoinMode) {
                    WarmTextField(
                        value = inviteCode,
                        onValueChange = {
                            inviteCode = it.uppercase()
                            onClearError()
                        },
                        label = "家庭邀请码（如 HJ-8K3P）",
                        placeholder = "输入管理员发来的邀请码",
                        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters)
                    )
                    Spacer(Modifier.height(12.dp))
                }

                WarmTextField(
                    value = username,
                    onValueChange = {
                        username = it.replace(" ", "")
                        onClearError()
                    },
                    label = if (isJoinMode) "登录账号（英文，用于后续登录）" else "登录账号（英文）",
                    placeholder = "如：mama / waipo / baba",
                    isError = usernameInvalid,
                    supportingText = if (usernameInvalid) {
                        "需以英文字母开头，3-24 位字母、数字或下划线"
                    } else if (isJoinMode) {
                        "注册后可凭此英文账号和密码在任意安卓手机登录"
                    } else null,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii)
                )

                if (isJoinMode) {
                    Spacer(Modifier.height(10.dp))
                    WarmTextField(
                        value = displayName,
                        onValueChange = {
                            displayName = it
                            onClearError()
                        },
                        label = "家庭称呼（选填，如 妈妈 / 外婆）",
                        placeholder = "不填则默认显示英文账号"
                    )
                }

                Spacer(Modifier.height(12.dp))

                WarmTextField(
                    value = password,
                    onValueChange = {
                        password = it
                        onClearError()
                    },
                    label = if (isJoinMode) "设置登录密码（至少 6 位）" else "登录密码",
                    placeholder = "请输入密码",
                    isPassword = true
                )

                if (!errorMessage.isNullOrBlank()) {
                    Spacer(Modifier.height(12.dp))
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(12.dp))
                            .background(HejiaColors.RoseSoft)
                            .padding(horizontal = 12.dp, vertical = 10.dp)
                    ) {
                        Text(
                            text = errorMessage,
                            color = HejiaColors.RoseInk,
                            fontSize = 13.sp
                        )
                    }
                }

                Spacer(Modifier.height(18.dp))

                val canSubmit = if (isJoinMode) {
                    !isBusy &&
                        inviteCode.trim().length >= 4 &&
                        USERNAME_REGEX.matches(cleanUsername) &&
                        password.length >= 6
                } else {
                    !isBusy && cleanUsername.isNotEmpty() && password.length >= 6
                }

                Button(
                    onClick = {
                        if (isJoinMode) {
                            onJoin(inviteCode, cleanUsername, displayName, password)
                        } else {
                            onLogin(cleanUsername, password)
                        }
                    },
                    enabled = canSubmit,
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(50.dp),
                    shape = RoundedCornerShape(16.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = HejiaColors.PrimaryCoral,
                        contentColor = Color.White,
                        disabledContainerColor = HejiaColors.PrimaryCoral.copy(alpha = 0.45f),
                        disabledContentColor = Color.White
                    )
                ) {
                    if (isBusy) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(20.dp),
                            strokeWidth = 2.dp,
                            color = Color.White
                        )
                    } else {
                        Text(
                            text = if (isJoinMode) "注册并加入家庭" else "登录回家",
                            fontSize = 16.sp,
                            fontWeight = FontWeight.SemiBold
                        )
                    }
                }
            }
        }

        Spacer(Modifier.height(20.dp))

        // 隐私边界提示
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(16.dp))
                .background(HejiaColors.PrimarySoft)
                .padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Icon(
                imageVector = Icons.Rounded.Lock,
                contentDescription = null,
                tint = HejiaColors.PrimaryDark,
                modifier = Modifier.size(18.dp)
            )
            Text(
                text = "已内置家庭云服务器，只需邀请码即可加入；仅同步宝宝健康、家庭待办与菜篮子，严格保护个人隐私。",
                fontSize = 12.sp,
                color = HejiaColors.InkCocoa.copy(alpha = 0.85f),
                lineHeight = 17.sp
            )
        }
    }

    if (showHiddenServerDialog) {
        var editingUrl by remember { mutableStateOf(serverUrl) }
        AlertDialog(
            onDismissRequest = { showHiddenServerDialog = false },
            containerColor = HejiaColors.CardWhite,
            shape = RoundedCornerShape(20.dp),
            title = { Text("高级设置 · 服务器地址", fontSize = 16.sp, fontWeight = FontWeight.Bold) },
            text = {
                WarmTextField(
                    value = editingUrl,
                    onValueChange = { editingUrl = it },
                    label = "家庭服务器地址",
                    placeholder = "http://120.53.118.246:8769",
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri)
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        onUpdateServerUrl(editingUrl)
                        showHiddenServerDialog = false
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = HejiaColors.PrimaryCoral)
                ) {
                    Text("保存", color = Color.White)
                }
            },
            dismissButton = {
                TextButton(onClick = { showHiddenServerDialog = false }) {
                    Text("取消", color = HejiaColors.MutedTaupe)
                }
            }
        )
    }
}

@Composable
private fun ModeTab(
    label: String,
    selected: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(11.dp))
            .background(if (selected) HejiaColors.CardWhite else Color.Transparent)
            .clickable(onClick = onClick)
            .padding(vertical = 10.dp),
        contentAlignment = Alignment.Center
    ) {
        Text(
            text = label,
            fontSize = 14.sp,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
            color = if (selected) HejiaColors.PrimaryDark else HejiaColors.MutedTaupe
        )
    }
}

@Composable
private fun WarmTextField(
    value: String,
    onValueChange: (String) -> Unit,
    label: String,
    placeholder: String,
    isPassword: Boolean = false,
    isError: Boolean = false,
    supportingText: String? = null,
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default
) {
    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        label = { Text(label, fontSize = 13.sp) },
        placeholder = { Text(placeholder, fontSize = 13.sp, color = HejiaColors.MutedTaupe.copy(alpha = 0.7f)) },
        supportingText = supportingText?.let {
            {
                Text(
                    text = it,
                    fontSize = 11.sp,
                    color = if (isError) HejiaColors.RoseInk else HejiaColors.MutedTaupe
                )
            }
        },
        isError = isError,
        singleLine = true,
        visualTransformation = if (isPassword) PasswordVisualTransformation() else VisualTransformation.None,
        keyboardOptions = if (isPassword) KeyboardOptions(keyboardType = KeyboardType.Password) else keyboardOptions,
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        colors = OutlinedTextFieldDefaults.colors(
            focusedBorderColor = HejiaColors.PrimaryCoral,
            unfocusedBorderColor = HejiaColors.BorderWarm,
            errorBorderColor = HejiaColors.RoseInk,
            focusedLabelColor = HejiaColors.PrimaryDark,
            unfocusedLabelColor = HejiaColors.MutedTaupe,
            cursorColor = HejiaColors.PrimaryCoral,
            focusedContainerColor = HejiaColors.BgCream.copy(alpha = 0.45f),
            unfocusedContainerColor = HejiaColors.BgCream.copy(alpha = 0.45f)
        )
    )
}
