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
import androidx.compose.ui.graphics.Color

val FONDO = Color(0xFF07090D)
val PANEL = Color(0xFF151B24)
val PANEL2 = Color(0xFF222B37)
val BORDE = Color(0xFF45526A)
val TEXTO = Color(0xFFFFFFFF)
val MUDO = Color(0xFFD0DAE6)
val AZUL = Color(0xFF5CCBFF)
val ROJO = Color(0xFFFF7A7A)
val NARANJA = Color(0xFFFFB454)
val VERDE = Color(0xFF4BE39A)
val VIOLETA = Color(0xFFB79CFF)
val ROSA = Color(0xFFFF5C93)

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
        if ((ServicioPasos.activo(this) || Alertas.config(this).activa) && androidx.core.content.ContextCompat.checkSelfPermission(
                this, android.Manifest.permission.ACTIVITY_RECOGNITION) == android.content.pm.PackageManager.PERMISSION_GRANTED)
            try { ServicioPasos.iniciar(this) } catch (e: Exception) { }
        kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.IO).launch {
            ServicioCaminata.subirFinal(applicationContext)     // por si una caminata quedo sin subir
        }
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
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
    val nombres = listOf("📈" to "Ahora", "🍽️" to "Comer", "🚶" to "Caminar", "🧠" to "Aprende", "⚙️" to "PC")
    Scaffold(
        containerColor = FONDO,
        bottomBar = {
            NavigationBar(containerColor = PANEL) {
                nombres.forEachIndexed { i, (ico, txt) ->
                    NavigationBarItem(
                        selected = pestana == i, onClick = { pestana = i },
                        icon = { Text(ico, style = MaterialTheme.typography.titleLarge) },
                        label = { Text(txt) },
                        colors = NavigationBarItemDefaults.colors(indicatorColor = PANEL2,
                            selectedTextColor = TEXTO, unselectedTextColor = MUDO),
                    )
                }
            }
        },
    ) { relleno ->
        Box(Modifier.fillMaxSize().padding(relleno)) {
            when (pestana) {
                0 -> PantallaAhora()
                1 -> PantallaComer(alGuardar = { pestana = 3 })
                2 -> PantallaCaminatas()
                3 -> PantallaAprendizaje()
                else -> PantallaConfig()
            }
        }
    }
}
