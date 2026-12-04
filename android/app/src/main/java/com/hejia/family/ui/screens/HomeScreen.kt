package com.hejia.family.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.CameraAlt
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.MedicalServices
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.ShoppingBasket
import androidx.compose.material.icons.rounded.Thermostat
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hejia.family.data.FamilyHomeData
import com.hejia.family.data.FamilyTodo
import com.hejia.family.data.GroceryItem
import com.hejia.family.ui.theme.HejiaColors
import java.util.Calendar

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun HomeScreen(
    userName: String,
    isRefreshing: Boolean,
    home: FamilyHomeData?,
    onRefresh: () -> Unit,
    onOpenQuickHealthLog: (kind: String, hint: String) -> Unit,
    onJumpToCameraChat: () -> Unit,
    onAddTodo: (title: String, dueAt: String) -> Unit,
    onToggleTodo: (id: Int, done: Boolean) -> Unit,
    onDeleteTodo: (id: Int) -> Unit,
    onAddGrocery: (name: String) -> Unit,
    onToggleGrocery: (id: Int, bought: Boolean) -> Unit,
    onDeleteGrocery: (id: Int) -> Unit
) {
    var showAddTodoDialog by remember { mutableStateOf(false) }
    var showAddGroceryDialog by remember { mutableStateOf(false) }

    val baby = home?.profiles?.firstOrNull { it.relation == "child" } ?: home?.profiles?.firstOrNull()
    val nextUpcoming = home?.upcomingHealth?.firstOrNull()
    val latestTempOrIllness = home?.healthEvents?.firstOrNull {
        it.profileId == baby?.id && (it.kind == "illness" || it.kind == "medication")
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(HejiaColors.BgCream),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        // 顶部暖心问候栏
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column {
                    Text(
                        text = "${greetingByHour()}，${userName.ifBlank { "家人" }}",
                        fontSize = 21.sp,
                        fontWeight = FontWeight.Bold,
                        color = HejiaColors.InkCocoa
                    )
                    Text(
                        text = "合家 · 今日温暖照护与家庭清单",
                        fontSize = 12.sp,
                        color = HejiaColors.MutedTaupe
                    )
                }
                IconButton(
                    onClick = onRefresh,
                    enabled = !isRefreshing,
                    modifier = Modifier
                        .size(40.dp)
                        .clip(CircleShape)
                        .background(HejiaColors.CardWhite)
                        .border(1.dp, HejiaColors.BorderWarm, CircleShape)
                ) {
                    if (isRefreshing) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(18.dp),
                            strokeWidth = 2.dp,
                            color = HejiaColors.PrimaryCoral
                        )
                    } else {
                        Icon(
                            imageVector = Icons.Rounded.Refresh,
                            contentDescription = "刷新",
                            tint = HejiaColors.PrimaryDark,
                            modifier = Modifier.size(20.dp)
                        )
                    }
                }
            }
        }

        // 宝宝暖杏守护 Hero 卡片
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
                    .padding(18.dp)
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                Text(
                                    text = baby?.name ?: "宝宝守护档案",
                                    fontSize = 21.sp,
                                    fontWeight = FontWeight.Bold,
                                    color = Color.White
                                )
                                if (!baby?.ageLabel.isNullOrBlank()) {
                                    Box(
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(12.dp))
                                            .background(Color.White.copy(alpha = 0.24f))
                                            .padding(horizontal = 9.dp, vertical = 3.dp)
                                    ) {
                                        Text(
                                            text = baby?.ageLabel.orEmpty(),
                                            fontSize = 12.sp,
                                            fontWeight = FontWeight.Medium,
                                            color = Color.White
                                        )
                                    }
                                }
                            }
                            Spacer(Modifier.height(4.dp))
                            Text(
                                text = when {
                                    nextUpcoming != null -> "下次安排：${nextUpcoming.title}（${nextUpcoming.nextDueDate}）"
                                    latestTempOrIllness != null -> "最近记录：${latestTempOrIllness.title}（${latestTempOrIllness.eventDate}）"
                                    else -> "近期状态平稳，点击下方快捷记体温或拍化验单"
                                },
                                fontSize = 12.sp,
                                color = Color.White.copy(alpha = 0.92f),
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                    }

                    // 三个快捷动作按钮
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        HeroQuickButton(
                            icon = Icons.Rounded.Thermostat,
                            label = "记体温",
                            modifier = Modifier.weight(1f),
                            onClick = { onOpenQuickHealthLog("illness", "腋温 ") }
                        )
                        HeroQuickButton(
                            icon = Icons.Rounded.MedicalServices,
                            label = "记用药",
                            modifier = Modifier.weight(1f),
                            onClick = { onOpenQuickHealthLog("medication", "") }
                        )
                        HeroQuickButton(
                            icon = Icons.Rounded.CameraAlt,
                            label = "拍化验单",
                            modifier = Modifier.weight(1f),
                            onClick = onJumpToCameraChat
                        )
                    }
                }
            }
        }

        // 家庭今日共享待办卡片
        item {
            WarmSectionCard(
                title = "家庭共享待办",
                subtitle = "${home?.todos?.count { !it.isDone } ?: 0} 项待办",
                actionLabel = "+ 添一条",
                onAction = { showAddTodoDialog = true }
            ) {
                val todos = home?.todos.orEmpty()
                if (todos.isEmpty()) {
                    Text(
                        text = "今天还没有家庭待办，点右上角“+ 添一条”或直接告诉小家~",
                        fontSize = 13.sp,
                        color = HejiaColors.MutedTaupe,
                        modifier = Modifier.padding(vertical = 8.dp)
                    )
                } else {
                    Column {
                        todos.forEachIndexed { idx, item ->
                            TodoRow(
                                item = item,
                                onToggle = { onToggleTodo(item.id, !item.isDone) },
                                onDelete = { onDeleteTodo(item.id) }
                            )
                            if (idx < todos.lastIndex) {
                                HorizontalDivider(
                                    color = HejiaColors.DividerWarm,
                                    thickness = 0.8.dp
                                )
                            }
                        }
                    }
                }
            }
        }

        // 家庭共享菜篮子卡片
        item {
            WarmSectionCard(
                title = "家庭菜篮子",
                subtitle = "${home?.groceries?.count { !it.bought } ?: 0} 样待买",
                actionLabel = "+ 加缺货",
                onAction = { showAddGroceryDialog = true }
            ) {
                val groceries = home?.groceries.orEmpty()
                if (groceries.isEmpty()) {
                    Row(
                        modifier = Modifier.padding(vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.ShoppingBasket,
                            contentDescription = null,
                            tint = HejiaColors.MutedTaupe,
                            modifier = Modifier.size(18.dp)
                        )
                        Text(
                            text = "家里缺牛奶、纸尿裤或蔬菜？随手记进菜篮子，全家人买菜直接勾掉。",
                            fontSize = 13.sp,
                            color = HejiaColors.MutedTaupe
                        )
                    }
                } else {
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        groceries.forEach { g ->
                            GroceryChip(
                                item = g,
                                onToggle = { onToggleGrocery(g.id, !g.bought) },
                                onDelete = { onDeleteGrocery(g.id) }
                            )
                        }
                    }
                }
            }
        }

        item { Spacer(Modifier.height(12.dp)) }
    }

    if (showAddTodoDialog) {
        AddTodoDialog(
            onDismiss = { showAddTodoDialog = false },
            onConfirm = { title, dueAt ->
                showAddTodoDialog = false
                onAddTodo(title, dueAt)
            }
        )
    }

    if (showAddGroceryDialog) {
        AddGroceryDialog(
            onDismiss = { showAddGroceryDialog = false },
            onConfirm = { name ->
                showAddGroceryDialog = false
                onAddGrocery(name)
            }
        )
    }
}

@Composable
private fun HeroQuickButton(
    icon: ImageVector,
    label: String,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    Row(
        modifier = modifier
            .clip(RoundedCornerShape(14.dp))
            .background(Color.White.copy(alpha = 0.22f))
            .clickable(onClick = onClick)
            .padding(vertical = 10.dp, horizontal = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Center
    ) {
        Icon(
            imageVector = icon,
            contentDescription = label,
            tint = Color.White,
            modifier = Modifier.size(17.dp)
        )
        Spacer(Modifier.width(5.dp))
        Text(
            text = label,
            fontSize = 13.sp,
            fontWeight = FontWeight.SemiBold,
            color = Color.White,
            maxLines = 1
        )
    }
}

@Composable
private fun WarmSectionCard(
    title: String,
    subtitle: String,
    actionLabel: String,
    onAction: () -> Unit,
    content: @Composable () -> Unit
) {
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(22.dp)),
        shape = RoundedCornerShape(22.dp),
        color = HejiaColors.CardWhite,
        shadowElevation = 1.dp
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        text = title,
                        fontSize = 16.sp,
                        fontWeight = FontWeight.Bold,
                        color = HejiaColors.InkCocoa
                    )
                    Text(
                        text = subtitle,
                        fontSize = 12.sp,
                        color = HejiaColors.MutedTaupe
                    )
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(14.dp))
                        .background(HejiaColors.PrimarySoft)
                        .clickable(onClick = onAction)
                        .padding(horizontal = 11.dp, vertical = 5.dp)
                ) {
                    Text(
                        text = actionLabel,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = HejiaColors.PrimaryDark
                    )
                }
            }
            Spacer(Modifier.height(10.dp))
            content()
        }
    }
}

@Composable
private fun TodoRow(
    item: FamilyTodo,
    onToggle: () -> Unit,
    onDelete: () -> Unit
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onToggle)
            .padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(
            modifier = Modifier
                .size(22.dp)
                .clip(CircleShape)
                .background(if (item.isDone) HejiaColors.PrimaryCoral else Color.Transparent)
                .border(
                    width = 1.8.dp,
                    color = if (item.isDone) HejiaColors.PrimaryCoral else HejiaColors.PrimaryLight,
                    shape = CircleShape
                ),
            contentAlignment = Alignment.Center
        ) {
            if (item.isDone) {
                Icon(
                    imageVector = Icons.Rounded.Check,
                    contentDescription = "已完成",
                    tint = Color.White,
                    modifier = Modifier.size(14.dp)
                )
            }
        }
        Spacer(Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = item.title,
                fontSize = 14.sp,
                fontWeight = FontWeight.Medium,
                color = if (item.isDone) HejiaColors.MutedTaupe else HejiaColors.InkCocoa,
                textDecoration = if (item.isDone) TextDecoration.LineThrough else TextDecoration.None
            )
            val meta = listOfNotNull(
                item.dueLabel.takeIf { it.isNotBlank() },
                item.note.takeIf { it.isNotBlank() }
            ).joinToString(" · ")
            if (meta.isNotBlank()) {
                Spacer(Modifier.height(2.dp))
                Text(
                    text = meta,
                    fontSize = 12.sp,
                    color = if (item.overdue) HejiaColors.RoseInk else HejiaColors.MutedTaupe,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
        }
        IconButton(onClick = onDelete, modifier = Modifier.size(32.dp)) {
            Icon(
                imageVector = Icons.Rounded.DeleteOutline,
                contentDescription = "删除",
                tint = HejiaColors.MutedTaupe.copy(alpha = 0.7f),
                modifier = Modifier.size(18.dp)
            )
        }
    }
}

@Composable
private fun GroceryChip(
    item: GroceryItem,
    onToggle: () -> Unit,
    onDelete: () -> Unit
) {
    Row(
        modifier = Modifier
            .clip(RoundedCornerShape(20.dp))
            .background(if (item.bought) HejiaColors.BgCream else HejiaColors.AmberSoft)
            .border(
                1.dp,
                if (item.bought) HejiaColors.BorderWarm else HejiaColors.Amber.copy(alpha = 0.6f),
                RoundedCornerShape(20.dp)
            )
            .clickable(onClick = onToggle)
            .padding(start = 12.dp, end = 6.dp, top = 7.dp, bottom = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(5.dp)
    ) {
        if (item.bought) {
            Icon(
                imageVector = Icons.Rounded.Check,
                contentDescription = null,
                tint = HejiaColors.PrimaryCoral,
                modifier = Modifier.size(14.dp)
            )
        }
        Text(
            text = item.name,
            fontSize = 13.sp,
            fontWeight = if (item.bought) FontWeight.Normal else FontWeight.Medium,
            color = if (item.bought) HejiaColors.MutedTaupe else HejiaColors.InkCocoa,
            textDecoration = if (item.bought) TextDecoration.LineThrough else TextDecoration.None
        )
        Icon(
            imageVector = Icons.Rounded.Close,
            contentDescription = "移除",
            tint = HejiaColors.MutedTaupe,
            modifier = Modifier
                .size(16.dp)
                .clip(CircleShape)
                .clickable(onClick = onDelete)
                .padding(1.dp)
        )
    }
}

@Composable
private fun AddTodoDialog(
    onDismiss: () -> Unit,
    onConfirm: (title: String, dueAt: String) -> Unit
) {
    var title by remember { mutableStateOf("") }
    var dueAt by remember { mutableStateOf("") }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = HejiaColors.CardWhite,
        shape = RoundedCornerShape(22.dp),
        title = {
            Text("添一条家庭待办", fontWeight = FontWeight.Bold, color = HejiaColors.InkCocoa)
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(
                    value = title,
                    onValueChange = { title = it },
                    label = { Text("待办事项") },
                    placeholder = { Text("如：明天上午带果果去社区打疫苗") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = HejiaColors.PrimaryCoral,
                        unfocusedBorderColor = HejiaColors.BorderWarm
                    )
                )
                OutlinedTextField(
                    value = dueAt,
                    onValueChange = { dueAt = it },
                    label = { Text("提醒时间（选填）") },
                    placeholder = { Text("如：2026-12-05 09:00") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = HejiaColors.PrimaryCoral,
                        unfocusedBorderColor = HejiaColors.BorderWarm
                    )
                )
            }
        },
        confirmButton = {
            Button(
                onClick = { if (title.isNotBlank()) onConfirm(title.trim(), dueAt.trim()) },
                enabled = title.isNotBlank(),
                shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(containerColor = HejiaColors.PrimaryCoral)
            ) {
                Text("添加", color = Color.White)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("取消", color = HejiaColors.MutedTaupe)
            }
        }
    )
}

@Composable
private fun AddGroceryDialog(
    onDismiss: () -> Unit,
    onConfirm: (name: String) -> Unit
) {
    var name by remember { mutableStateOf("") }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = HejiaColors.CardWhite,
        shape = RoundedCornerShape(22.dp),
        title = {
            Text("加到家庭菜篮子", fontWeight = FontWeight.Bold, color = HejiaColors.InkCocoa)
        },
        text = {
            OutlinedTextField(
                value = name,
                onValueChange = { name = it },
                label = { Text("缺什么？") },
                placeholder = { Text("如：鲜牛奶、纸尿裤 L 码、小番茄") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                colors = OutlinedTextFieldDefaults.colors(
                    focusedBorderColor = HejiaColors.PrimaryCoral,
                    unfocusedBorderColor = HejiaColors.BorderWarm
                )
            )
        },
        confirmButton = {
            Button(
                onClick = { if (name.isNotBlank()) onConfirm(name.trim()) },
                enabled = name.isNotBlank(),
                shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(containerColor = HejiaColors.PrimaryCoral)
            ) {
                Text("加入", color = Color.White)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("取消", color = HejiaColors.MutedTaupe)
            }
        }
    )
}

private fun greetingByHour(): String {
    val hour = Calendar.getInstance().get(Calendar.HOUR_OF_DAY)
    return when (hour) {
        in 5..11 -> "早上好"
        in 12..13 -> "中午好"
        in 14..18 -> "下午好"
        else -> "晚上好"
    }
}
