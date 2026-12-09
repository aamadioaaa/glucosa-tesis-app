package ar.utn.glucosa

import android.widget.Toast
import org.json.JSONObject
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.TextButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.AlertDialog
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.material3.FilterChip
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
    var editando by remember { mutableStateOf<MiComida?>(null) }
    var recargar by remember { mutableStateOf(0) }
    val alcance = rememberCoroutineScope()
    LaunchedEffect(recargar) {
        while (true) {
            try { datos = Api.datos(ctx, 3); error = null } catch (e: Exception) { error = e.message }
            delay(60_000)
        }
    }
    editando?.let { c ->
        DialogoEditarComida(c, alCerrar = { editando = null }) { cambios ->
            alcance.launch {
                try {
                    val r = Api.editarComida(ctx, cambios)
                    Toast.makeText(ctx, if (r.optBoolean("reaprende")) "Guardado: se vuelve a aprender con los datos nuevos"
                        else "Guardado", Toast.LENGTH_SHORT).show()
                    editando = null; recargar++
                } catch (e: Exception) { Toast.makeText(ctx, "No se pudo guardar: ${e.message}", Toast.LENGTH_LONG).show() }
            }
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
        TarjetaEvaluacion(d.evaluacion)
        TarjetaEjercicioAprendido(d.aprendizajeEj)
        d.misComidas.forEach { c ->
            Tarjeta(c.desc.ifBlank { "(sin descripción)" }) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("${hhmm(c.t)} · HC ${c.hc.ifBlank { "–" }} g · P ${c.p.ifBlank { "–" }} g · G ${c.g.ifBlank { "–" }} g",
                        color = MUDO, fontSize = 13.sp, modifier = Modifier.weight(1f))
                    OutlinedButton(onClick = { editando = c }) { Text("✏️ Editar") }
                }
                if (c.contexto.isNotBlank()) {
                    Text(if (c.estado == "esperando") "🔀 Por ahora se mezcla con:" else "🔀 Escenario mezclado:",
                        color = VIOLETA, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 4.dp))
                    c.contexto.split(" | ").forEach { Text("• $it", color = TEXTO, fontSize = 13.sp) }
                } else if (c.estado == "ok") Text("Escenario: comida sola (sin otras comidas ni ejercicio en las 2 h)",
                    color = MUDO, fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp))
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


@Composable
fun DialogoEditarComida(c: MiComida, alCerrar: () -> Unit, alGuardar: (JSONObject) -> Unit) {
    val zona = java.time.ZoneId.systemDefault()
    val fecha = java.time.Instant.ofEpochMilli(c.t).atZone(zona)
    var desc by remember { mutableStateOf(c.desc) }
    var hora by remember { mutableStateOf("%02d:%02d".format(fecha.hour, fecha.minute)) }
    var hc by remember { mutableStateOf(c.hc.removeSuffix(".0")) }
    var p by remember { mutableStateOf(c.p.removeSuffix(".0")) }
    var g by remember { mutableStateOf(c.g.removeSuffix(".0")) }
    var fibra by remember { mutableStateOf(c.fibra.removeSuffix(".0")) }
    var kcal by remember { mutableStateOf(c.kcal.removeSuffix(".0")) }
    val num = KeyboardOptions(keyboardType = KeyboardType.Decimal)
    AlertDialog(
        onDismissRequest = alCerrar,
        title = { Text("Editar comida") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                OutlinedTextField(desc, { desc = it }, Modifier.fillMaxWidth(), label = { Text("Descripción") }, minLines = 2)
                OutlinedTextField(hora, { hora = it }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Hora (HH:MM)") })
                Row {
                    OutlinedTextField(hc, { hc = it }, Modifier.weight(1f).padding(end = 4.dp), singleLine = true, label = { Text("HC g") }, keyboardOptions = num)
                    OutlinedTextField(p, { p = it }, Modifier.weight(1f).padding(end = 4.dp), singleLine = true, label = { Text("Prot g") }, keyboardOptions = num)
                    OutlinedTextField(g, { g = it }, Modifier.weight(1f), singleLine = true, label = { Text("Grasa g") }, keyboardOptions = num)
                }
                Row {
                    OutlinedTextField(fibra, { fibra = it }, Modifier.weight(1f).padding(end = 4.dp), singleLine = true, label = { Text("Fibra g") }, keyboardOptions = num)
                    OutlinedTextField(kcal, { kcal = it }, Modifier.weight(1f), singleLine = true, label = { Text("kcal") }, keyboardOptions = num)
                }
                Text("Si cambiás la hora o los números y la comida ya se había aprendido, se vuelve a aprender.",
                    color = MUDO, fontSize = 12.sp, modifier = Modifier.padding(top = 6.dp))
            }
        },
        confirmButton = {
            TextButton(onClick = {
                val m = Regex("""^(\d{1,2}):(\d{2})$""").find(hora.trim())
                val o = JSONObject().put("id", c.id).put("descripcion", desc.trim())
                    .put("carbohidratos_g", hc.trim().replace(',', '.')).put("proteinas_g", p.trim().replace(',', '.'))
                    .put("grasas_g", g.trim().replace(',', '.')).put("fibra_g", fibra.trim().replace(',', '.'))
                    .put("calorias_kcal", kcal.trim().replace(',', '.'))
                if (m != null) {
                    val nueva = fecha.withHour(m.groupValues[1].toInt().coerceIn(0, 23)).withMinute(m.groupValues[2].toInt().coerceIn(0, 59))
                    if (nueva.toInstant().toEpochMilli() / 60000 != c.t / 60000)
                        o.put("hora_comida_utc", nueva.toInstant().toString())
                }
                // mandar solo lo que cambio (el servidor tambien compara)
                if (desc.trim() == c.desc) o.remove("descripcion")
                if (hc.trim() == c.hc.removeSuffix(".0")) o.remove("carbohidratos_g")
                if (p.trim() == c.p.removeSuffix(".0")) o.remove("proteinas_g")
                if (g.trim() == c.g.removeSuffix(".0")) o.remove("grasas_g")
                if (fibra.trim() == c.fibra.removeSuffix(".0")) o.remove("fibra_g")
                if (kcal.trim() == c.kcal.removeSuffix(".0")) o.remove("calorias_kcal")
                alGuardar(o)
            }) { Text("Guardar") }
        },
        dismissButton = { TextButton(onClick = alCerrar) { Text("Cancelar") } },
    )
}


/** Lo aprendido del ejercicio: efecto neto (sin las comidas mezcladas) de caminata y pesas. */
@Composable
fun TarjetaEjercicioAprendido(e: JSONObject) {
    val tipos = e.optJSONObject("tipos") ?: return
    val tMin = e.optJSONArray("t_min") ?: return
    Tarjeta("🏃 Lo que aprendió del ejercicio") {
        val series = mutableListOf<Serie>()
        val leyenda = mutableListOf<Pair<androidx.compose.ui.graphics.Color, String>>()
        for ((tp, nombre, color) in listOf(Triple("caminata", "Caminata", VERDE), Triple("pesas", "Pesas", NARANJA))) {
            val i = tipos.optJSONObject(tp) ?: continue
            val n = i.optInt("n")
            if (n == 0) {
                Text("$nombre: todavía sin sesiones aprendidas", color = MUDO, fontSize = 13.sp)
                continue
            }
            fun signo(v: Double) = (if (v > 0) "+" else "") + "%.0f".format(v)
            Text("$nombre: $n sesión(es) de ~${i.optDouble("minutos_medio").toInt()}′", color = color,
                fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 4.dp))
            Text("En promedio ${signo(i.optDouble("cambio_fin"))} mg/dL al terminar · ${signo(i.optDouble("cambio_30"))} a los 30′ · " +
                    "${signo(i.optDouble("cambio_60"))} a la hora", color = TEXTO, fontSize = 13.sp)
            if (i.optInt("n_mezcladas") > 0)
                Text("${i.optInt("n_mezcladas")} de $n mezcladas con comidas (ya descontadas)", color = MUDO, fontSize = 12.sp)
            val neto = i.optJSONArray("neto_medio")
            if (neto != null) {
                series += Serie((0 until minOf(neto.length(), tMin.length())).map {
                    Punto(tMin.optLong(it) * 60_000, neto.optDouble(it))
                }, color, 2.5f)
                leyenda += color to nombre.lowercase()
            }
        }
        if (series.isNotEmpty()) {
            Grafico(series, lineasH = listOf(0.0 to TEXTO.copy(alpha = 0.35f)),
                etiquetaX = { "${if (it >= 0) "+" else ""}${it / 60_000}′" }, alto = 160.dp)
            Leyenda(leyenda)
            Text("Cambio neto de la glucosa desde que empezás (sin lo que aportan las comidas). " +
                    "Se usa en los escenarios de “caminando” y “con pesas” al predecir una comida.",
                color = MUDO, fontSize = 12.sp)
        }
    }
}


/** Error del pronostico de glucosa contra lo que paso, comparado con "copiar" el valor actual. */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun TarjetaEvaluacion(e: JSONObject) {
    var todo by remember { mutableStateOf(false) }
    val f = e.optJSONArray(if (todo) "todo" else "ultimas_24h") ?: return
    if (f.length() == 0) return
    Tarjeta("📏 ¿Le gana el pronóstico a copiar?") {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            FilterChip(selected = !todo, onClick = { todo = false }, label = { Text("24 h") })
            FilterChip(selected = todo, onClick = { todo = true }, label = { Text("todo") })
        }
        Row(Modifier.fillMaxWidth().padding(top = 6.dp)) {
            listOf("", "pronóst.", "S = 0", "copiar", "mejora").forEach {
                Text(it, color = MUDO, fontSize = 12.sp, modifier = Modifier.weight(1f))
            }
        }
        for (i in 0 until f.length()) {
            val r = f.getJSONObject(i)
            val cop = r.optDouble("copiar")
            fun col(v: Double) = when { v < cop - 0.2 -> VERDE; v > cop + 0.2 -> ROJO; else -> TEXTO }
            val p = r.optDouble("pronostico"); val s0 = r.optDouble("s0"); val m = r.optDouble("mejora_pct")
            Row(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
                Text("+${r.optInt("h")}′", color = TEXTO, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                Text("%.1f".format(p), color = col(p), fontSize = 15.sp, modifier = Modifier.weight(1f))
                Text(if (s0.isNaN()) "–" else "%.1f".format(s0), color = col(s0), fontSize = 15.sp, modifier = Modifier.weight(1f))
                Text("%.1f".format(cop), color = TEXTO, fontSize = 15.sp, modifier = Modifier.weight(1f))
                Text((if (m > 0) "+" else "") + "%.0f%%".format(m), color = if (m > 0) VERDE else ROJO,
                    fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            }
        }
        Text("Error medio en mg/dL contra lo que pasó. “Copiar” = suponer que la glucosa se queda donde está. " +
                "Verde = mejor que copiar.", color = MUDO, fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp))
    }
}
