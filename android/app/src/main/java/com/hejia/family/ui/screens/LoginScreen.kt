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
import androidx.compose.material.icons.rounded.ExpandLess
import androidx.compose.material.icons.rounded.ExpandMore
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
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
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hejia.family.ui.theme.HejiaColors

@Composable
fun LoginScreen(
    initialServerUrl: String,
    isBusy: Boolean,
    errorMessage: String?,
    onClearError: () -> Unit,
    onJoin: (serverUrl: String, inviteCode: String, name: String, password: String) -> Unit,
    onLogin: (serverUrl: String, name: String, password: String) -> Unit
) {
    var isJoinMode by remember { mutableStateOf(true) }
    var serverUrl by remember { mutableStateOf(initialServerUrl) }
    var showServerField by remember { mutableStateOf(false) }
    var inviteCode by remember { mutableStateOf("") }
    var name by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }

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
                ),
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

        // 白色暖边登录卡片
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(24.dp)),
            shape = RoundedCornerShape(24.dp),
            color = HejiaColors.CardWhite,
            shadowElevation = 2.dp
        ) {
            Column(modifier = Modifier.padding(20.dp)) {
                // 双模式切换
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(HejiaColors.BgCream)
                        .padding(4.dp)
                ) {
                    ModeTab(
                        label = "邀请码加入",
                        selected = isJoinMode,
                        modifier = Modifier.weight(1f),
                        onClick = {
                            isJoinMode = true
                            onClearError()
                        }
                    )
                    ModeTab(
                        label = "已有账号登录",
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
                        placeholder = "向管理员获取 6 位邀请码",
                        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters)
                    )
                    Spacer(Modifier.height(12.dp))
                }

                WarmTextField(
                    value = name,
                    onValueChange = {
                        name = it
                        onClearError()
                    },
                    label = if (isJoinMode) "你的称呼（如 妈妈 / 外婆）" else "账号称呼",
                    placeholder = "请输入称呼"
                )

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

                Spacer(Modifier.height(10.dp))

                // 可折叠服务器地址配置（默认已填好云服务器）
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(10.dp))
                        .clickable { showServerField = !showServerField }
                        .padding(vertical = 6.dp, horizontal = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Text(
                        text = "家庭服务器：${serverUrl.removePrefix("http://").removePrefix("https://")}",
                        fontSize = 12.sp,
                        color = HejiaColors.MutedTaupe
                    )
                    Icon(
                        imageVector = if (showServerField) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore,
                        contentDescription = "展开服务器地址",
                        tint = HejiaColors.MutedTaupe,
                        modifier = Modifier.size(18.dp)
                    )
                }

                if (showServerField) {
                    Spacer(Modifier.height(6.dp))
                    WarmTextField(
                        value = serverUrl,
                        onValueChange = { serverUrl = it },
                        label = "服务器地址",
                        placeholder = "http://120.53.118.246:8769",
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri)
                    )
                }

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

                Button(
                    onClick = {
                        if (isJoinMode) {
                            onJoin(serverUrl, inviteCode, name, password)
                        } else {
                            onLogin(serverUrl, name, password)
                        }
                    },
                    enabled = !isBusy && name.isNotBlank() && password.length >= 6 && (!isJoinMode || inviteCode.isNotBlank()),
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
                            text = if (isJoinMode) "加入家庭空间" else "登录回家",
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
                text = "家庭版仅同步宝宝健康、家庭待办与菜篮子，与管理员工作和个人隐私完全隔离。",
                fontSize = 12.sp,
                color = HejiaColors.InkCocoa.copy(alpha = 0.85f),
                lineHeight = 17.sp
            )
        }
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
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default
) {
    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        label = { Text(label, fontSize = 13.sp) },
        placeholder = { Text(placeholder, fontSize = 13.sp, color = HejiaColors.MutedTaupe.copy(alpha = 0.7f)) },
        singleLine = true,
        visualTransformation = if (isPassword) PasswordVisualTransformation() else androidx.compose.ui.text.input.VisualTransformation.None,
        keyboardOptions = if (isPassword) KeyboardOptions(keyboardType = KeyboardType.Password) else keyboardOptions,
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        colors = OutlinedTextFieldDefaults.colors(
            focusedBorderColor = HejiaColors.PrimaryCoral,
            unfocusedBorderColor = HejiaColors.BorderWarm,
            focusedLabelColor = HejiaColors.PrimaryDark,
            unfocusedLabelColor = HejiaColors.MutedTaupe,
            cursorColor = HejiaColors.PrimaryCoral,
            focusedContainerColor = HejiaColors.BgCream.copy(alpha = 0.45f),
            unfocusedContainerColor = HejiaColors.BgCream.copy(alpha = 0.45f)
        )
    )
}
