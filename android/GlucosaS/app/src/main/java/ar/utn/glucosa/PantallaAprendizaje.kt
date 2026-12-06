package ar.utn.glucosa

import android.widget.Toast
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@Composable
fun PantallaAprendizaje() {
    val ctx = LocalContext.current
    var datos by remember { mutableStateOf<Datos?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) {
        while (true) {
            try { datos = Api.datos(ctx, 3); error = null } catch (e: Exception) { error = e.message }
            delay(60_000)
        }
    }
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp)) {
        val d = datos
        if (d == null) {
            Tarjeta { Text(error?.let { "Sin conexión con la PC: $it" } ?: "cargando…", color = MUDO) }
            return@Column
        }
        val a = d.aprendizaje
        Tarjeta("Lo que aprendió") {
            val n = a.optInt("n_episodios")
            Text("$n comida(s) aprendida(s)", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = TEXTO)
            Text("Modo: ${a.optString("modo", "solo a priori")}", color = MUDO, fontSize = 13.sp)
            val rp = a.num("rmse_a_priori"); val rv = a.num("rmse_loo")
            if (rp != null) Text("Error del a priori genérico: ${rp.toInt()} mg/dL", color = TEXTO, fontSize = 14.sp)
            if (rv != null) Text("Error de la red con comidas que no vio: ${rv.toInt()} mg/dL", color = VERDE, fontSize = 14.sp)
            Spacer(Modifier.height(6.dp))
            Text("Cada comida se aprende cuando pasan 2 h. La red profunda corrige al a priori con tus respuestas reales; " +
                    "a partir de ~10 comidas la corrección empieza a pesar y con ~40 la predicción es tuya.",
                color = MUDO, fontSize = 12.sp)
        }
        d.misComidas.forEach { c ->
            Tarjeta(c.desc.ifBlank { "(sin descripción)" }) {
                Text("${hhmm(c.t)} · HC ${c.hc.ifBlank { "–" }} g · P ${c.p.ifBlank { "–" }} g · G ${c.g.ifBlank { "–" }} g",
                    color = MUDO, fontSize = 13.sp)
                when {
                    c.estado == "esperando" -> Text("⏳ Esperando la respuesta: faltan ${c.faltaMin} min", color = NARANJA, fontSize = 14.sp)
                    c.estado != "ok" -> Text("⚠️ ${c.estado} (hubo huecos en la glucosa)", color = NARANJA, fontSize = 14.sp)
                    else -> {
                        val g0 = c.g0 ?: 0.0
                        // eje de 0 a 120 min, sirve tanto para episodios viejos (5′) como nuevos (1′)
                        fun eje(n: Int) = (0 until n).map { it * (120L * 60_000 / maxOf(1, n - 1)) }
                        val real = c.realDg!!
                        val series = mutableListOf(Serie(eje(real.size).zip(real).map { Punto(it.first, g0 + it.second) }, AZUL, 2.5f))
                        c.predG?.let { pg -> series += Serie(eje(pg.size).zip(pg).map { Punto(it.first, it.second) }, VIOLETA, 2f, punteada = true) }
                        Grafico(series, rangoVerde = 70.0 to 180.0, etiquetaX = { "+${it / 60_000}′" }, alto = 150.dp)
                        Leyenda(listOf(AZUL to "real", VIOLETA to "lo que predijo antes de comer"))
                        val pico = c.realDg.maxOrNull() ?: 0.0
                        Text("✅ Aprendida · subida máxima +${pico.toInt()} mg/dL", color = VERDE, fontSize = 13.sp)
                    }
                }
            }
        }
    }
}
