package ar.utn.glucosa

import android.os.Bundle
import kotlinx.coroutines.launch
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.size
import androidx.compose.ui.graphics.Color

/** Tema: claro (estilo lector de glucosa, alto contraste) u oscuro. Se elige en PC → Lectura. */
object Tema {
    val claro = androidx.compose.runtime.mutableStateOf(true)
    fun cargar(ctx: android.content.Context) {
        claro.value = ctx.getSharedPreferences("glucosa", 0).getBoolean("tema_claro", true)
    }
    fun guardar(ctx: android.content.Context, v: Boolean) {
        claro.value = v
        ctx.getSharedPreferences("glucosa", 0).edit().putBoolean("tema_claro", v).apply()
    }
}
private fun t(claro: Long, oscuro: Long) = Color(if (Tema.claro.value) claro else oscuro)
val FONDO get() = t(0xFFEEF1F5, 0xFF07090D)
val PANEL get() = t(0xFFFFFFFF, 0xFF151B24)
val PANEL2 get() = t(0xFFE3E8EF, 0xFF222B37)
val BORDE get() = t(0xFFC3CCD8, 0xFF45526A)
val TEXTO get() = t(0xFF0F1722, 0xFFFFFFFF)
val MUDO get() = t(0xFF3A4656, 0xFFD0DAE6)
val AZUL get() = t(0xFF0B63C9, 0xFF5CCBFF)
val ROJO get() = t(0xFFC62828, 0xFFFF7A7A)
val NARANJA get() = t(0xFFD96A00, 0xFFFFB454)
val VERDE get() = t(0xFF1B8A4B, 0xFF4BE39A)
val VIOLETA get() = t(0xFF5B3FC4, 0xFFB79CFF)
val ROSA get() = t(0xFFC2185B, 0xFFFF5C93)
/** Linea neutra (pronostico, cero): negra en tema claro, blanca en oscuro. */
val NEUTRO get() = TEXTO

/** Escala del texto de toda la app (se elige en la pestaña PC, tarjeta "Lectura"). */
object Lectura {
    val escala = androidx.compose.runtime.mutableFloatStateOf(1.3f)
    fun cargar(ctx: android.content.Context) {
        escala.floatValue = ctx.getSharedPreferences("glucosa", 0).getFloat("escala_texto", 1.3f)
    }
    fun guardar(ctx: android.content.Context, v: Float) {
        escala.floatValue = v
        ctx.getSharedPreferences("glucosa", 0).edit().putFloat("escala_texto", v).apply()
    }
}

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Lectura.cargar(this)
        Tema.cargar(this)
        if ((ServicioPasos.activo(this) || Alertas.config(this).activa) && androidx.core.content.ContextCompat.checkSelfPermission(
                this, android.Manifest.permission.ACTIVITY_RECOGNITION) == android.content.pm.PackageManager.PERMISSION_GRANTED)
            try { ServicioPasos.iniciar(this) } catch (e: Exception) { }
        kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.IO).launch {
            ServicioCaminata.subirFinal(applicationContext)     // por si una caminata quedo sin subir
            Api.sincronizarTailscale(applicationContext)        // direccion "fuera de casa" automatica
        }
        setContent {
            MaterialTheme(
                colorScheme = if (Tema.claro.value) androidx.compose.material3.lightColorScheme(
                    primary = AZUL, secondary = VERDE, background = FONDO, surface = PANEL,
                    onBackground = TEXTO, onSurface = TEXTO, surfaceVariant = PANEL2, outline = BORDE,
                    onSurfaceVariant = MUDO,
                ) else darkColorScheme(
                    primary = AZUL, secondary = VERDE, background = FONDO, surface = PANEL,
                    onBackground = TEXTO, onSurface = TEXTO, surfaceVariant = PANEL2, outline = BORDE,
                )
            ) {
                val d = androidx.compose.ui.platform.LocalDensity.current
                androidx.compose.runtime.CompositionLocalProvider(
                    androidx.compose.ui.platform.LocalDensity provides
                        androidx.compose.ui.unit.Density(d.density, d.fontScale * Lectura.escala.floatValue)
                ) { App() }
            }
        }
    }
}

@androidx.compose.runtime.Composable
fun App() {
    var pestana by rememberSaveable { mutableIntStateOf(0) }
    val nombres = listOf(R.drawable.ic_tab_ahora to "Ahora", R.drawable.ic_tab_comer to "Comer",
        R.drawable.ic_tab_caminar to "Ejercicio", R.drawable.ic_tab_aprende to "Aprende", R.drawable.ic_tab_pc to "PC")
    Scaffold(
        containerColor = FONDO,
        bottomBar = {
            NavigationBar(containerColor = PANEL) {
                nombres.forEachIndexed { i, (ico, txt) ->
                    NavigationBarItem(
                        selected = pestana == i, onClick = { pestana = i },
                        icon = { androidx.compose.material3.Icon(androidx.compose.ui.res.painterResource(ico), txt,
                            Modifier.size(26.dp)) },
                        label = {
                            // tamaño fijo en dp: no crece con la escala de lectura, así no se corta
                            val fs = with(androidx.compose.ui.platform.LocalDensity.current) { 12.dp.toSp() }
                            Text(txt, fontSize = fs, maxLines = 1, softWrap = false,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Visible)
                        },
                        colors = NavigationBarItemDefaults.colors(indicatorColor = AZUL.copy(alpha = 0.15f),
                            selectedIconColor = AZUL, unselectedIconColor = MUDO,
                            selectedTextColor = AZUL, unselectedTextColor = MUDO),
                    )
                }
            }
        },
    ) { relleno ->
        Box(Modifier.fillMaxSize().padding(relleno)) {
            when (pestana) {
                0 -> PantallaAhora()
                1 -> PantallaComer(alGuardar = { pestana = 3 })
                2 -> PantallaEjercicio()
                3 -> PantallaAprendizaje()
                else -> PantallaConfig()
            }
        }
    }
}
