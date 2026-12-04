package com.hejia.family.ui.screens

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.speech.RecognizerIntent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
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
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.CameraAlt
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Image
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.hejia.family.data.ChatMessage
import com.hejia.family.ui.theme.HejiaColors
import com.hejia.family.util.ImageHelper
import kotlinx.coroutines.launch

private val QUICK_PROMPTS = listOf(
    "帮我记果果刚才量体温 37.6°C，并设 4 小时后复测提醒",
    "把鲜牛奶和纸尿裤加进家庭菜篮子",
    "果果下次疫苗或体检是什么时候？",
    "宝宝最近辅食怎么搭配比较温和？"
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ChatScreen(
    messages: List<ChatMessage>,
    isSending: Boolean,
    onSendMessage: (text: String, imageBase64: String) -> Unit,
    onShowToast: (String) -> Unit
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val listState = rememberLazyListState()

    var inputText by remember { mutableStateOf("") }
    var attachedImageBase64 by remember { mutableStateOf("") }
    var attachedImageLabel by remember { mutableStateOf("") }

    // 拍照识别（药盒 / 化验单）
    val cameraLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.TakePicturePreview()
    ) { bitmap ->
        if (bitmap != null) {
            scope.launch {
                attachedImageBase64 = ImageHelper.bitmapToBase64Jpeg(bitmap)
                attachedImageLabel = "已拍摄照片"
                onShowToast("照片已就绪，可直接点击发送让小家识别")
            }
        }
    }

    // 相册选图
    val galleryLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.GetContent()
    ) { uri ->
        if (uri != null) {
            scope.launch {
                val b64 = ImageHelper.uriToBase64Jpeg(context, uri)
                if (b64 != null) {
                    attachedImageBase64 = b64
                    attachedImageLabel = "已选相册图片"
                    onShowToast("图片已附带，可直接点击发送")
                } else {
                    onShowToast("图片读取失败，请重试")
                }
            }
        }
    }

    // 系统中文语音输入
    val speechLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            val matches = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
            val spoken = matches?.firstOrNull().orEmpty()
            if (spoken.isNotBlank()) {
                inputText = if (inputText.isBlank()) spoken else "$inputText $spoken"
            }
        }
    }

    LaunchedEffect(messages.size, isSending) {
        if (messages.isNotEmpty()) {
            listState.animateScrollToItem(messages.size - 1)
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(HejiaColors.BgCream)
            .imePadding()
    ) {
        // 顶部标题栏
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(HejiaColors.CardWhite)
                .padding(horizontal = 16.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Box(
                    modifier = Modifier
                        .size(34.dp)
                        .clip(CircleShape)
                        .background(HejiaColors.PrimarySoft),
                    contentAlignment = Alignment.Center
                ) {
                    Icon(
                        imageVector = Icons.Rounded.AutoAwesome,
                        contentDescription = null,
                        tint = HejiaColors.PrimaryCoral,
                        modifier = Modifier.size(18.dp)
                    )
                }
                Column {
                    Text(
                        text = "问小家",
                        fontSize = 17.sp,
                        fontWeight = FontWeight.Bold,
                        color = HejiaColors.InkCocoa
                    )
                    Text(
                        text = "可记体温、加菜篮子、拍药盒/化验单",
                        fontSize = 11.sp,
                        color = HejiaColors.MutedTaupe
                    )
                }
            }
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(12.dp))
                    .background(HejiaColors.AmberSoft)
                    .padding(horizontal = 9.dp, vertical = 4.dp)
            ) {
                Text(
                    text = "家庭隔离版",
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Medium,
                    color = HejiaColors.AmberInk
                )
            }
        }

        // 快捷提问胶囊
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 14.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            QUICK_PROMPTS.forEach { prompt ->
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(18.dp))
                        .background(HejiaColors.CardWhite)
                        .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(18.dp))
                        .clickable(enabled = !isSending) {
                            onSendMessage(prompt, "")
                        }
                        .padding(horizontal = 12.dp, vertical = 7.dp)
                ) {
                    Text(
                        text = prompt.take(15) + if (prompt.length > 15) "…" else "",
                        fontSize = 12.sp,
                        color = HejiaColors.InkCocoa
                    )
                }
            }
        }

        // 对话消息列表
        LazyColumn(
            state = listState,
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
            contentPadding = PaddingValues(horizontal = 14.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            if (messages.isEmpty()) {
                item {
                    WelcomeBubble()
                }
            }

            items(messages, key = { "${it.id}_${it.role}_${it.createdAt}" }) { msg ->
                ChatBubble(msg = msg)
            }

            if (isSending) {
                item {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        modifier = Modifier
                            .clip(RoundedCornerShape(18.dp))
                            .background(HejiaColors.CardWhite)
                            .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(18.dp))
                            .padding(horizontal = 14.dp, vertical = 10.dp)
                    ) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(14.dp),
                            strokeWidth = 2.dp,
                            color = HejiaColors.PrimaryCoral
                        )
                        Text(
                            text = "小家正在思考并核对家庭档案…",
                            fontSize = 13.sp,
                            color = HejiaColors.MutedTaupe
                        )
                    }
                }
            }
        }

        // 附带照片预览条
        if (attachedImageBase64.isNotBlank()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(HejiaColors.PrimarySoft)
                    .padding(horizontal = 14.dp, vertical = 7.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Image,
                        contentDescription = null,
                        tint = HejiaColors.PrimaryDark,
                        modifier = Modifier.size(16.dp)
                    )
                    Text(
                        text = "$attachedImageLabel · 可直接发送或补充问题",
                        fontSize = 12.sp,
                        color = HejiaColors.PrimaryDark
                    )
                }
                Icon(
                    imageVector = Icons.Rounded.Close,
                    contentDescription = "移除图片",
                    tint = HejiaColors.PrimaryDark,
                    modifier = Modifier
                        .size(18.dp)
                        .clickable {
                            attachedImageBase64 = ""
                            attachedImageLabel = ""
                        }
                )
            }
        }

        // 底部输入工具栏（拍照 + 相册 + 语音 + 输入框 + 发送）
        Surface(
            modifier = Modifier.fillMaxWidth(),
            color = HejiaColors.CardWhite,
            shadowElevation = 4.dp
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 10.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(4.dp)
            ) {
                IconButton(
                    onClick = { cameraLauncher.launch(null) },
                    enabled = !isSending,
                    modifier = Modifier.size(38.dp)
                ) {
                    Icon(
                        imageVector = Icons.Rounded.CameraAlt,
                        contentDescription = "拍照识别",
                        tint = HejiaColors.PrimaryDark,
                        modifier = Modifier.size(21.dp)
                    )
                }

                IconButton(
                    onClick = { galleryLauncher.launch("image/*") },
                    enabled = !isSending,
                    modifier = Modifier.size(38.dp)
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Image,
                        contentDescription = "相册选图",
                        tint = HejiaColors.MutedTaupe,
                        modifier = Modifier.size(21.dp)
                    )
                }

                IconButton(
                    onClick = {
                        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                            putExtra(
                                RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM
                            )
                            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN")
                            putExtra(RecognizerIntent.EXTRA_PROMPT, "请对小家说话…")
                        }
                        try {
                            speechLauncher.launch(intent)
                        } catch (_: ActivityNotFoundException) {
                            onShowToast("当前手机未安装系统语音识别，可直接点输入法麦克风说话")
                        }
                    },
                    enabled = !isSending,
                    modifier = Modifier.size(38.dp)
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Mic,
                        contentDescription = "语音输入",
                        tint = HejiaColors.PrimaryCoral,
                        modifier = Modifier.size(21.dp)
                    )
                }

                OutlinedTextField(
                    value = inputText,
                    onValueChange = { inputText = it },
                    placeholder = {
                        Text(
                            text = "问问小家，或记一笔家事…",
                            fontSize = 13.sp,
                            color = HejiaColors.MutedTaupe.copy(alpha = 0.7f)
                        )
                    },
                    maxLines = 3,
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(20.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = HejiaColors.PrimaryCoral,
                        unfocusedBorderColor = HejiaColors.BorderWarm,
                        focusedContainerColor = HejiaColors.BgCream,
                        unfocusedContainerColor = HejiaColors.BgCream
                    )
                )

                val canSend = !isSending && (inputText.isNotBlank() || attachedImageBase64.isNotBlank())
                Box(
                    modifier = Modifier
                        .size(42.dp)
                        .clip(CircleShape)
                        .background(
                            if (canSend) HejiaColors.PrimaryCoral else HejiaColors.PrimaryCoral.copy(alpha = 0.35f)
                        )
                        .clickable(enabled = canSend) {
                            val textToSend = inputText
                            val imgToSend = attachedImageBase64
                            inputText = ""
                            attachedImageBase64 = ""
                            attachedImageLabel = ""
                            onSendMessage(textToSend, imgToSend)
                        },
                    contentAlignment = Alignment.Center
                ) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Rounded.Send,
                        contentDescription = "发送",
                        tint = Color.White,
                        modifier = Modifier.size(19.dp)
                    )
                }
            }
        }
    }
}

@Composable
private fun WelcomeBubble() {
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(20.dp))
            .background(HejiaColors.CardWhite)
            .border(1.dp, HejiaColors.BorderWarm, RoundedCornerShape(20.dp))
            .padding(16.dp)
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                text = "你好呀，我是家庭助手小家",
                fontSize = 15.sp,
                fontWeight = FontWeight.Bold,
                color = HejiaColors.InkCocoa
            )
            Text(
                text = "你可以直接跟我说话、打字，或点左下角相机拍药盒/化验单：\n• 「记一下果果刚才腋温 37.8°，4 小时后提醒复测」\n• 「家里鲜牛奶和纸尿裤快用完了，加到菜篮子」\n• 「看看这张儿童退烧药说明书怎么喂」",
                fontSize = 13.sp,
                lineHeight = 20.sp,
                color = HejiaColors.InkCocoa.copy(alpha = 0.85f)
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ChatBubble(msg: ChatMessage) {
    val isUser = msg.role == "user"
    Column(
        modifier = Modifier.fillMaxWidth(),
        horizontalAlignment = if (isUser) Alignment.End else Alignment.Start
    ) {
        if (!isUser) {
            Text(
                text = "小家",
                fontSize = 11.sp,
                color = HejiaColors.MutedTaupe,
                modifier = Modifier.padding(start = 6.dp, bottom = 3.dp)
            )
        } else if (msg.senderName.isNotBlank()) {
            Text(
                text = msg.senderName,
                fontSize = 11.sp,
                color = HejiaColors.MutedTaupe,
                modifier = Modifier.padding(end = 6.dp, bottom = 3.dp)
            )
        }

        Box(
            modifier = Modifier
                .widthIn(max = 300.dp)
                .clip(
                    RoundedCornerShape(
                        topStart = 18.dp,
                        topEnd = 18.dp,
                        bottomStart = if (isUser) 18.dp else 6.dp,
                        bottomEnd = if (isUser) 6.dp else 18.dp
                    )
                )
                .background(if (isUser) HejiaColors.PrimaryCoral else HejiaColors.CardWhite)
                .then(
                    if (!isUser) Modifier.border(
                        1.dp,
                        HejiaColors.BorderWarm,
                        RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp, bottomStart = 6.dp, bottomEnd = 18.dp)
                    ) else Modifier
                )
                .padding(horizontal = 14.dp, vertical = 10.dp)
        ) {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    text = msg.content,
                    fontSize = 14.sp,
                    lineHeight = 21.sp,
                    color = if (isUser) Color.White else HejiaColors.InkCocoa
                )
                if (msg.actionsTaken.isNotEmpty()) {
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        msg.actionsTaken.forEach { act ->
                            Row(
                                modifier = Modifier
                                    .clip(RoundedCornerShape(10.dp))
                                    .background(HejiaColors.AmberSoft)
                                    .padding(horizontal = 8.dp, vertical = 4.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp)
                            ) {
                                Icon(
                                    imageVector = Icons.Rounded.CheckCircle,
                                    contentDescription = null,
                                    tint = HejiaColors.AmberInk,
                                    modifier = Modifier.size(13.dp)
                                )
                                Text(
                                    text = act,
                                    fontSize = 11.sp,
                                    color = HejiaColors.AmberInk,
                                    fontWeight = FontWeight.Medium
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}
