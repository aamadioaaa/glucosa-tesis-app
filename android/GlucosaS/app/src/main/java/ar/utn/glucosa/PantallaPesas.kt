package ar.utn.glucosa

import android.annotation.SuppressLint
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView

/** Pestaña Ejercicio: elige entre la caminata con GPS y el registro de pesas. */
@Composable
fun PantallaEjercicio() {
    var modo by rememberSaveable { mutableIntStateOf(0) }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, top = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("🚶 Caminata", "🏋️ Pesas").forEachIndexed { i, txt ->
                val m = Modifier.weight(1f)
                if (modo == i)
                    Button(onClick = { }, modifier = m,
                        colors = ButtonDefaults.buttonColors(containerColor = AZUL)) { Text(txt, fontSize = 16.sp, color = FONDO) }
                else
                    OutlinedButton(onClick = { modo = i }, modifier = m) { Text(txt, fontSize = 16.sp, color = TEXTO) }
            }
        }
        Box(Modifier.fillMaxSize()) {
            if (modo == 0) PantallaCaminatas() else PantallaPesas()
        }
    }
}

/** Registro de sesiones de pesas: pagina /pesas del servidor de la PC (pesas.py). */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun PantallaPesas() {
    val ctx = LocalContext.current
    var recargar by remember { mutableIntStateOf(0) }
    val url = Api.baseActiva(ctx) + "/pesas?solo=1" + (if (Tema.claro.value) "&claro=1" else "")
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.padding(horizontal = 12.dp, vertical = 6.dp)) {
            OutlinedButton(onClick = { recargar++ }) { Text("Actualizar") }
        }
        AndroidView(
            factory = { c ->
                WebView(c).apply {
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.textZoom = (100 * Lectura.escala.floatValue).toInt()
                    setBackgroundColor(FONDO.toArgb())
                    webViewClient = WebViewClient()
                    loadUrl(url)
                }
            },
            update = { w -> if (recargar > 0 && w.tag != recargar) { w.tag = recargar; w.loadUrl(url) } },
            modifier = Modifier.fillMaxWidth().weight(1f).padding(8.dp),
        )
    }
}
