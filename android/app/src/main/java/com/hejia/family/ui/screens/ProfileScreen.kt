package com.hejia.family.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Logout
import androidx.compose.material.icons.rounded.CloudDone
import androidx.compose.material.icons.rounded.Group
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.VerifiedUser
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hejia.family.data.FamilyHomeData
import com.hejia.family.ui.theme.HejiaColors

@Composable
fun ProfileScreen(
    userName: String,
    username: String,
    userRole: String,
    home: FamilyHomeData?,
    onRefresh: () -> Unit,
    onLogout: () -> Unit
) {
    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(HejiaColors.BgCream),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        // 顶部个人卡片
        item {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(24.dp))
                    .background(
                        Brush.linearGradient(
                            listOf(HejiaColors.PrimaryLight, HejiaColors.PrimaryDark)
                        )
                    )
                    .padding(20.dp)
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier
                            .size(56.dp)
                            .clip(CircleShape)
                            .background(Color.White.copy(alpha = 0.25f)),
                        contentAlignment = Alignment.Center
                    ) {
                        Text(
                            text = userName.take(1).ifBlank { "家" },
                            fontSize = 24.sp,
                            fontWeight = FontWeight.Bold,
                            color = Color.White
                        )
                    }
                    Spacer(Modifier.width(14.dp))
                    Column {
                        Text(
                            text = if (username.isNotBlank() && username != userName) {
                                "$userName (@$username)"
                            } else {
                                userName.ifBlank { "家庭成员" }
                            },
                            fontSize = 20.sp,
                            fontWeight = FontWeight.Bold,
                            color = Color.White
                        )
                        Spacer(Modifier.height(4.dp))
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(10.dp))
                                .background(Color.White.copy(alpha = 0.22f))
                                .padding(horizontal = 9.dp, vertical = 3.dp)
                        ) {
                            Text(
                                text = if (userRole == "owner") "家庭管理员" else "家庭成员 · 共享空间",
                                fontSize = 12.sp,
                                color = Color.White
                            )
                        }
                    }
                }
            }
        }

        // 严格隐私隔离边界卡
        item {
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(22.dp)),
                shape = RoundedCornerShape(22.dp),
                color = HejiaColors.CardWhite
            ) {
                Row(
                    modifier = Modifier.padding(16.dp),
                    verticalAlignment = Alignment.Top,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    Box(
                        modifier = Modifier
                            .size(40.dp)
                            .clip(RoundedCornerShape(12.dp))
                            .background(HejiaColors.AmberSoft),
                        contentAlignment = Alignment.Center
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.VerifiedUser,
                            contentDescription = null,
                            tint = HejiaColors.AmberInk,
                            modifier = Modifier.size(22.dp)
                        )
                    }
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(
                            text = "家庭数据严格隐私隔离",
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Bold,
                            color = HejiaColors.InkCocoa
                        )
                        Text(
                            text = "本应用仅同步宝宝与家人健康档案、家庭共享待办、菜篮子及家庭版小家 AI；管理员的工作资料、投资记录与个人私密笔记已在服务端硬隔离。",
                            fontSize = 12.sp,
                            lineHeight = 18.sp,
                            color = HejiaColors.MutedTaupe
                        )
                    }
                }
            }
        }

        // 家庭成员名单
        item {
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(22.dp)),
                shape = RoundedCornerShape(22.dp),
                color = HejiaColors.CardWhite
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Group,
                            contentDescription = null,
                            tint = HejiaColors.PrimaryCoral,
                            modifier = Modifier.size(19.dp)
                        )
                        Text(
                            text = "已加入的家人（${home?.members?.size ?: 1}）",
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Bold,
                            color = HejiaColors.InkCocoa
                        )
                    }
                    Spacer(Modifier.height(10.dp))
                    val members = home?.members.orEmpty()
                    if (members.isEmpty()) {
                        Text("暂无其他成员信息", fontSize = 13.sp, color = HejiaColors.MutedTaupe)
                    } else {
                        members.forEachIndexed { idx, m ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.SpaceBetween
                            ) {
                                Text(
                                    text = if (m.username.isNotBlank() && m.username != m.name) {
                                        "${m.name} (@${m.username})"
                                    } else {
                                        m.name
                                    },
                                    fontSize = 14.sp,
                                    fontWeight = FontWeight.Medium,
                                    color = HejiaColors.InkCocoa
                                )
                                Text(
                                    text = if (m.role == "owner") "管理员" else "家人",
                                    fontSize = 12.sp,
                                    color = if (m.role == "owner") HejiaColors.PrimaryDark else HejiaColors.MutedTaupe
                                )
                            }
                            if (idx < members.lastIndex) {
                                HorizontalDivider(color = HejiaColors.DividerWarm, thickness = 0.8.dp)
                            }
                        }
                    }
                }
            }
        }

        // 服务器连接状态
        item {
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(22.dp)),
                shape = RoundedCornerShape(22.dp),
                color = HejiaColors.CardWhite
            ) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.CloudDone,
                            contentDescription = null,
                            tint = HejiaColors.PrimaryCoral,
                            modifier = Modifier.size(19.dp)
                        )
                        Text(
                            text = "家庭服务器连接",
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Bold,
                            color = HejiaColors.InkCocoa
                        )
                    }
                    Text(
                        text = "合家云端服务器 · 已连接同步",
                        fontSize = 13.sp,
                        color = HejiaColors.MutedTaupe
                    )
                    OutlinedButton(
                        onClick = onRefresh,
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(14.dp),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = HejiaColors.PrimaryDark)
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Refresh,
                            contentDescription = null,
                            modifier = Modifier.size(17.dp)
                        )
                        Spacer(Modifier.width(6.dp))
                        Text("立即同步最新家庭数据")
                    }
                }
            }
        }

        // 退出登录
        item {
            Button(
                onClick = onLogout,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(48.dp),
                shape = RoundedCornerShape(16.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = HejiaColors.RoseSoft,
                    contentColor = HejiaColors.RoseInk
                )
            ) {
                Icon(
                    imageVector = Icons.AutoMirrored.Rounded.Logout,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp)
                )
                Spacer(Modifier.width(8.dp))
                Text("退出当前账号", fontWeight = FontWeight.SemiBold)
            }
        }

        item { Spacer(Modifier.height(12.dp)) }
    }
}
