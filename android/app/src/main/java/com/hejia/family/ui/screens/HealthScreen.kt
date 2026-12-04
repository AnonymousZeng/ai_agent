package com.hejia.family.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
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
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.LocalHospital
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hejia.family.data.FamilyHomeData
import com.hejia.family.data.HealthEvent
import com.hejia.family.data.HealthProfile
import com.hejia.family.ui.theme.HejiaColors

@Composable
fun HealthScreen(
    home: FamilyHomeData?,
    selectedProfileId: Int?,
    onSelectProfile: (Int) -> Unit,
    onOpenLogDialog: (profileId: Int) -> Unit
) {
    val profiles = home?.profiles.orEmpty()
    val currentProfile: HealthProfile? = profiles.firstOrNull { it.id == selectedProfileId }
        ?: profiles.firstOrNull()
    val filteredEvents = home?.healthEvents.orEmpty().filter { ev ->
        currentProfile == null || ev.profileId == currentProfile.id
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(HejiaColors.BgCream),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        // 顶部标题与记录按钮
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Column {
                    Text(
                        text = "家人健康档案",
                        fontSize = 20.sp,
                        fontWeight = FontWeight.Bold,
                        color = HejiaColors.InkCocoa
                    )
                    Text(
                        text = "疫苗 · 体温用药 · 过敏史全家人实时同步",
                        fontSize = 12.sp,
                        color = HejiaColors.MutedTaupe
                    )
                }
                if (currentProfile != null) {
                    Row(
                        modifier = Modifier
                            .clip(RoundedCornerShape(18.dp))
                            .background(HejiaColors.PrimaryCoral)
                            .clickable { onOpenLogDialog(currentProfile.id) }
                            .padding(horizontal = 13.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.Add,
                            contentDescription = "记一条",
                            tint = Color.White,
                            modifier = Modifier.size(16.dp)
                        )
                        Text(
                            text = "记一条",
                            fontSize = 13.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = Color.White
                        )
                    }
                }
            }
        }

        // 成员切换胶囊栏
        if (profiles.isNotEmpty()) {
            item {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    profiles.forEach { p ->
                        val active = p.id == currentProfile?.id
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(20.dp))
                                .background(if (active) HejiaColors.PrimaryCoral else HejiaColors.CardWhite)
                                .border(
                                    1.dp,
                                    if (active) HejiaColors.PrimaryCoral else HejiaColors.BorderWarm,
                                    RoundedCornerShape(20.dp)
                                )
                                .clickable { onSelectProfile(p.id) }
                                .padding(horizontal = 16.dp, vertical = 8.dp)
                        ) {
                            Text(
                                text = if (p.ageLabel.isNotBlank()) "${p.name} · ${p.ageLabel}" else p.name,
                                fontSize = 13.sp,
                                fontWeight = if (active) FontWeight.SemiBold else FontWeight.Normal,
                                color = if (active) Color.White else HejiaColors.InkCocoa
                            )
                        }
                    }
                }
            }
        }

        // 当前成员核心健康卡（过敏史 + 常用医院 + 出生日期）
        if (currentProfile != null) {
            item {
                Surface(
                    modifier = Modifier
                        .fillMaxWidth()
                        .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(22.dp)),
                    shape = RoundedCornerShape(22.dp),
                    color = HejiaColors.CardWhite,
                    shadowElevation = 1.dp
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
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
                                    text = currentProfile.name,
                                    fontSize = 18.sp,
                                    fontWeight = FontWeight.Bold,
                                    color = HejiaColors.InkCocoa
                                )
                                if (currentProfile.ageLabel.isNotBlank()) {
                                    Box(
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(10.dp))
                                            .background(HejiaColors.PrimarySoft)
                                            .padding(horizontal = 8.dp, vertical = 3.dp)
                                    ) {
                                        Text(
                                            text = currentProfile.ageLabel,
                                            fontSize = 12.sp,
                                            fontWeight = FontWeight.Medium,
                                            color = HejiaColors.PrimaryDark
                                        )
                                    }
                                }
                            }
                            if (currentProfile.birthDate.isNotBlank()) {
                                Text(
                                    text = "生日 ${currentProfile.birthDate}",
                                    fontSize = 12.sp,
                                    color = HejiaColors.MutedTaupe
                                )
                            }
                        }

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(10.dp)
                        ) {
                            // 过敏史小卡
                            Box(
                                modifier = Modifier
                                    .weight(1f)
                                    .clip(RoundedCornerShape(14.dp))
                                    .background(
                                        if (currentProfile.allergies.isNotBlank()) HejiaColors.RoseSoft
                                        else HejiaColors.BgCream
                                    )
                                    .padding(11.dp)
                            ) {
                                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                                    ) {
                                        Icon(
                                            imageVector = Icons.Rounded.WarningAmber,
                                            contentDescription = null,
                                            tint = if (currentProfile.allergies.isNotBlank()) HejiaColors.RoseInk else HejiaColors.MutedTaupe,
                                            modifier = Modifier.size(14.dp)
                                        )
                                        Text(
                                            text = "过敏史",
                                            fontSize = 11.sp,
                                            color = HejiaColors.MutedTaupe
                                        )
                                    }
                                    Text(
                                        text = currentProfile.allergies.ifBlank { "暂无过敏记录" },
                                        fontSize = 13.sp,
                                        fontWeight = FontWeight.Medium,
                                        color = if (currentProfile.allergies.isNotBlank()) HejiaColors.RoseInk else HejiaColors.InkCocoa
                                    )
                                }
                            }

                            // 常用医院小卡
                            Box(
                                modifier = Modifier
                                    .weight(1f)
                                    .clip(RoundedCornerShape(14.dp))
                                    .background(HejiaColors.AmberSoft)
                                    .padding(11.dp)
                            ) {
                                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                                    ) {
                                        Icon(
                                            imageVector = Icons.Rounded.LocalHospital,
                                            contentDescription = null,
                                            tint = HejiaColors.AmberInk,
                                            modifier = Modifier.size(14.dp)
                                        )
                                        Text(
                                            text = "常用医院",
                                            fontSize = 11.sp,
                                            color = HejiaColors.MutedTaupe
                                        )
                                    }
                                    Text(
                                        text = currentProfile.hospital.ifBlank { "未填写" },
                                        fontSize = 13.sp,
                                        fontWeight = FontWeight.Medium,
                                        color = HejiaColors.InkCocoa
                                    )
                                }
                            }
                        }

                        if (currentProfile.notes.isNotBlank()) {
                            Text(
                                text = "备注：${currentProfile.notes}",
                                fontSize = 12.sp,
                                color = HejiaColors.MutedTaupe
                            )
                        }
                    }
                }
            }
        } else {
            item {
                Surface(
                    modifier = Modifier
                        .fillMaxWidth()
                        .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(20.dp)),
                    shape = RoundedCornerShape(20.dp),
                    color = HejiaColors.CardWhite
                ) {
                    Text(
                        text = "尚未建立家人健康档案，可先在管理员网页端添加宝宝和家人信息，或直接对“小家”说记一条宝宝体温。",
                        fontSize = 13.sp,
                        color = HejiaColors.MutedTaupe,
                        modifier = Modifier.padding(16.dp)
                    )
                }
            }
        }

        // 时间轴标题
        item {
            Text(
                text = "健康记录时间轴（${filteredEvents.size}）",
                fontSize = 15.sp,
                fontWeight = FontWeight.Bold,
                color = HejiaColors.InkCocoa,
                modifier = Modifier.padding(top = 4.dp)
            )
        }

        if (filteredEvents.isEmpty()) {
            item {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(18.dp))
                        .background(HejiaColors.CardWhite)
                        .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(18.dp))
                        .padding(18.dp)
                ) {
                    Text(
                        text = "还没有记录，点右上角“+ 记一条”记录体温、用药或疫苗吧。",
                        fontSize = 13.sp,
                        color = HejiaColors.MutedTaupe
                    )
                }
            }
        } else {
            items(filteredEvents, key = { it.id }) { ev ->
                HealthTimelineCard(ev = ev)
            }
        }

        item { Spacer(Modifier.height(12.dp)) }
    }
}

@Composable
private fun HealthTimelineCard(ev: HealthEvent) {
    val (kindLabel, accentColor, pillBg) = when (ev.kind) {
        "vaccine" -> Triple("疫苗", HejiaColors.AmberInk, HejiaColors.AmberSoft)
        "illness" -> Triple("体温/不适", HejiaColors.RoseInk, HejiaColors.RoseSoft)
        "medication" -> Triple("用药", HejiaColors.PrimaryDark, HejiaColors.PrimarySoft)
        "growth" -> Triple("成长", HejiaColors.AmberInk, HejiaColors.AmberSoft)
        else -> Triple("体检", HejiaColors.MutedTaupe, HejiaColors.BgCream)
    }

    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(18.dp)),
        shape = RoundedCornerShape(18.dp),
        color = HejiaColors.CardWhite
    ) {
        Row(modifier = Modifier.padding(14.dp)) {
            Box(
                modifier = Modifier
                    .width(4.dp)
                    .height(48.dp)
                    .clip(RoundedCornerShape(4.dp))
                    .background(accentColor)
            )
            Spacer(Modifier.width(12.dp))
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(5.dp)
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(10.dp))
                            .background(pillBg)
                            .padding(horizontal = 8.dp, vertical = 2.dp)
                    ) {
                        Text(
                            text = kindLabel,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = accentColor
                        )
                    }
                    Text(
                        text = ev.eventDate,
                        fontSize = 12.sp,
                        color = HejiaColors.MutedTaupe
                    )
                }
                Text(
                    text = ev.title,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = HejiaColors.InkCocoa
                )
                if (ev.details.isNotBlank()) {
                    Text(
                        text = ev.details,
                        fontSize = 13.sp,
                        color = HejiaColors.MutedTaupe,
                        lineHeight = 18.sp
                    )
                }
                if (ev.nextDueDate.isNotBlank()) {
                    Text(
                        text = "下次提醒日期：${ev.nextDueDate}",
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Medium,
                        color = HejiaColors.PrimaryDark
                    )
                }
            }
        }
    }
}
