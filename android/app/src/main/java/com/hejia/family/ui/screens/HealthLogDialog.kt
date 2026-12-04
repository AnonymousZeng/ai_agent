package com.hejia.family.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hejia.family.data.HealthProfile
import com.hejia.family.ui.theme.HejiaColors

private val HEALTH_KINDS = listOf(
    "illness" to "体温 / 不适",
    "medication" to "用药记录",
    "vaccine" to "疫苗接种",
    "checkup" to "体检 / 复查",
    "growth" to "身高 / 体重"
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun HealthLogDialog(
    profiles: List<HealthProfile>,
    initialProfileId: Int?,
    initialKind: String = "illness",
    initialTitleHint: String = "",
    onDismiss: () -> Unit,
    onConfirm: (
        profileId: Int,
        kind: String,
        title: String,
        details: String,
        nextDueDate: String,
        autoRemindHours: Int
    ) -> Unit
) {
    var selectedProfileId by remember {
        mutableStateOf(initialProfileId ?: profiles.firstOrNull()?.id ?: 0)
    }
    var kind by remember { mutableStateOf(initialKind) }
    var title by remember { mutableStateOf(initialTitleHint) }
    var details by remember { mutableStateOf("") }
    var nextDueDate by remember { mutableStateOf("") }
    var remind4Hours by remember { mutableStateOf(initialKind == "illness" || initialKind == "medication") }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = HejiaColors.CardWhite,
        shape = RoundedCornerShape(24.dp),
        title = {
            Text(
                text = "记录健康情况",
                fontSize = 18.sp,
                fontWeight = FontWeight.Bold,
                color = HejiaColors.InkCocoa
            )
        },
        text = {
            Column(
                modifier = Modifier.verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                if (profiles.size > 1) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("记录对象", fontSize = 12.sp, color = HejiaColors.MutedTaupe)
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            profiles.forEach { p ->
                                val active = p.id == selectedProfileId
                                Box(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(20.dp))
                                        .background(if (active) HejiaColors.PrimaryCoral else HejiaColors.BgCream)
                                        .border(
                                            1.dp,
                                            if (active) HejiaColors.PrimaryCoral else HejiaColors.BorderWarm,
                                            RoundedCornerShape(20.dp)
                                        )
                                        .clickable { selectedProfileId = p.id }
                                        .padding(horizontal = 12.dp, vertical = 6.dp)
                                ) {
                                    Text(
                                        text = p.name,
                                        fontSize = 13.sp,
                                        color = if (active) Color.White else HejiaColors.InkCocoa,
                                        fontWeight = if (active) FontWeight.SemiBold else FontWeight.Normal
                                    )
                                }
                            }
                        }
                    }
                }

                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("记录类型", fontSize = 12.sp, color = HejiaColors.MutedTaupe)
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        HEALTH_KINDS.forEach { (k, label) ->
                            val active = k == kind
                            Box(
                                modifier = Modifier
                                    .clip(RoundedCornerShape(16.dp))
                                    .background(if (active) HejiaColors.PrimarySoft else HejiaColors.BgCream)
                                    .border(
                                        1.dp,
                                        if (active) HejiaColors.PrimaryCoral else HejiaColors.BorderWarm,
                                        RoundedCornerShape(16.dp)
                                    )
                                    .clickable { kind = k }
                                    .padding(horizontal = 10.dp, vertical = 5.dp)
                            ) {
                                Text(
                                    text = label,
                                    fontSize = 12.sp,
                                    color = if (active) HejiaColors.PrimaryDark else HejiaColors.InkCocoa,
                                    fontWeight = if (active) FontWeight.SemiBold else FontWeight.Normal
                                )
                            }
                        }
                    }
                }

                OutlinedTextField(
                    value = title,
                    onValueChange = { title = it },
                    label = { Text("标题 / 数值", fontSize = 13.sp) },
                    placeholder = {
                        Text(
                            when (kind) {
                                "illness" -> "如：腋温 37.8°C，精神还好"
                                "medication" -> "如：布洛芬混悬液 2.5ml"
                                "vaccine" -> "如：百白破第 2 针"
                                else -> "如：身高 70cm 体重 8.5kg"
                            },
                            fontSize = 13.sp
                        )
                    },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = HejiaColors.PrimaryCoral,
                        unfocusedBorderColor = HejiaColors.BorderWarm,
                        focusedLabelColor = HejiaColors.PrimaryDark
                    )
                )

                OutlinedTextField(
                    value = details,
                    onValueChange = { details = it },
                    label = { Text("补充说明（选填）", fontSize = 13.sp) },
                    placeholder = { Text("如：物理降温、多喝温水", fontSize = 13.sp) },
                    maxLines = 2,
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = HejiaColors.PrimaryCoral,
                        unfocusedBorderColor = HejiaColors.BorderWarm,
                        focusedLabelColor = HejiaColors.PrimaryDark
                    )
                )

                if (kind == "vaccine" || kind == "checkup") {
                    OutlinedTextField(
                        value = nextDueDate,
                        onValueChange = { nextDueDate = it },
                        label = { Text("下次预约日期（选填，YYYY-MM-DD）", fontSize = 12.sp) },
                        placeholder = { Text("如：2027-01-15", fontSize = 13.sp) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(14.dp),
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = HejiaColors.PrimaryCoral,
                            unfocusedBorderColor = HejiaColors.BorderWarm,
                            focusedLabelColor = HejiaColors.PrimaryDark
                        )
                    )
                }

                // 4 小时复测提醒开关
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(HejiaColors.AmberSoft)
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "4 小时后自动复测提醒",
                            fontSize = 13.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = HejiaColors.InkCocoa
                        )
                        Text(
                            text = "自动添一条高优家庭待办，全员同步",
                            fontSize = 11.sp,
                            color = HejiaColors.MutedTaupe
                        )
                    }
                    Switch(
                        checked = remind4Hours,
                        onCheckedChange = { remind4Hours = it },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = Color.White,
                            checkedTrackColor = HejiaColors.PrimaryCoral
                        )
                    )
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    if (selectedProfileId > 0 && title.isNotBlank()) {
                        onConfirm(
                            selectedProfileId,
                            kind,
                            title.trim(),
                            details.trim(),
                            nextDueDate.trim(),
                            if (remind4Hours) 4 else 0
                        )
                    }
                },
                enabled = selectedProfileId > 0 && title.isNotBlank(),
                shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = HejiaColors.PrimaryCoral,
                    contentColor = Color.White
                )
            ) {
                Text("保存记录")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("取消", color = HejiaColors.MutedTaupe)
            }
        }
    )
}
