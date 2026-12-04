package com.hejia.family.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

// 暖杏奶油家庭风调色板（与原型 v2.0 一致，无冷色调）
object HejiaColors {
    val BgCream = Color(0xFFFBF7F2)
    val CardWhite = Color(0xFFFFFFFF)
    val BorderWarm = Color(0xFFF0E6DB)
    val DividerWarm = Color(0xFFF3EAE0)

    val PrimaryCoral = Color(0xFFE07A5F)
    val PrimaryLight = Color(0xFFEB8A6C)
    val PrimaryDark = Color(0xFFD96B4D)
    val PrimarySoft = Color(0xFFFFF1E6)

    val Amber = Color(0xFFF2B866)
    val AmberSoft = Color(0xFFFFF4DE)
    val AmberInk = Color(0xFFB37422)

    val RoseSoft = Color(0xFFFFEAE6)
    val RoseInk = Color(0xFFC84B3E)

    val InkCocoa = Color(0xFF3D2C24)
    val MutedTaupe = Color(0xFF8C776B)
    val InputFill = Color(0xFFF7F1EA)
}

private val WarmFamilyColorScheme = lightColorScheme(
    primary = HejiaColors.PrimaryCoral,
    onPrimary = Color.White,
    primaryContainer = HejiaColors.PrimarySoft,
    onPrimaryContainer = HejiaColors.PrimaryDark,
    secondary = HejiaColors.Amber,
    onSecondary = HejiaColors.InkCocoa,
    secondaryContainer = HejiaColors.AmberSoft,
    onSecondaryContainer = HejiaColors.AmberInk,
    background = HejiaColors.BgCream,
    onBackground = HejiaColors.InkCocoa,
    surface = HejiaColors.CardWhite,
    onSurface = HejiaColors.InkCocoa,
    surfaceVariant = HejiaColors.InputFill,
    onSurfaceVariant = HejiaColors.MutedTaupe,
    outline = HejiaColors.BorderWarm,
    error = HejiaColors.RoseInk,
    onError = Color.White,
    errorContainer = HejiaColors.RoseSoft,
    onErrorContainer = HejiaColors.RoseInk,
)

@Composable
fun HejiaFamilyTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = WarmFamilyColorScheme,
        content = content
    )
}
