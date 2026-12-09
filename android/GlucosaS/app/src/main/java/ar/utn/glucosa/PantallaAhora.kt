package ar.utn.glucosa

import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import org.json.JSONObject
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.background
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay

val FLECHAS = mapOf("1" to "↓", "2" to "↘", "3" to "→", "4" to "↗", "5" to "↑")

/** Tarjeta para graficos: casi sin margen lateral, para que el grafico use todo el ancho. */
@Composable
fun TarjetaGrafico(titulo: String, derecha: @Composable () -> Unit = {}, contenido: @Composable () -> Unit) {
    Card(
        Modifier.fillMaxWidth().padding(horizontal = 4.dp, vertical = 6.dp),
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = PANEL),
    ) {
        Column(Modifier.padding(start = 6.dp, end = 6.dp, top = 12.dp, bottom = 10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(horizontal = 8.dp)) {
                Text(titulo, color = TEXTO, fontSize = 18.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                derecha()
            }
            Spacer(Modifier.height(6.dp))
            contenido()
        }
    }
}

@Composable
fun Tarjeta(titulo: String? = null, contenido: @Composable () -> Unit) {
    Card(
        Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)
            .border(1.dp, BORDE, RoundedCornerShape(18.dp)),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = PANEL),
    ) {
        Column(Modifier.padding(14.dp)) {
            if (titulo != null) {
                Text(titulo.uppercase(), color = MUDO, fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
                    letterSpacing = 0.8.sp)
                Spacer(Modifier.height(8.dp))
            }
            contenido()
        }
    }
}

val TENDENCIA_TXT = mapOf("1" to "bajando rápido", "2" to "bajando", "3" to "estable", "4" to "subiendo", "5" to "subiendo rápido")

fun colorGlucosa(g: Double): Color = when {
    g < 70 || g > 250 -> ROJO
    g > 180 -> NARANJA
    else -> VERDE
}

fun franjasDe(d: Datos): List<Franja> = d.eventos.map {
    val esAlba = it.tipo == "alba"
    Franja(it.a, it.b, if (esAlba) VIOLETA else ROSA, if (esAlba) "🌅" else "🍔",
        "${it.tipo} ${it.cat}", tenue = it.estado == "en curso")
} + d.ejercicios.map { Franja(it.a, it.b, VERDE, "🚶", it.act) }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PantallaAhora() {
    val ctx = LocalContext.current
    var datos by remember { mutableStateOf<Datos?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var horas by remember { mutableIntStateOf(12) }
    LaunchedEffect(horas) {
        while (true) {
            try { datos = Api.datos(ctx, horas); error = null } catch (e: Exception) { error = e.message }
            delay(30_000)
        }
    }
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp)) {
        val d = datos
        Tarjeta {
            val u = d?.actual?.lastOrNull()
            // lectura actual: medidor semicircular con aguja, valor grande y tendencia
            Medidor(u?.v, d?.tendencia)
            Text(
                when {
                    error != null && d == null -> "Sin conexión con la PC. Revisá la pestaña PC."
                    u != null -> "Última lectura ${hhmm(u.t)} · hace ${((System.currentTimeMillis() - u.t) / 60000)} min" +
                            (d?.pronostico?.getOrNull(29)?.let { " · en 30′ ≈ ${it.g.toInt()}" } ?: "")
                    else -> "cargando…"
                }, color = MUDO, fontSize = 14.sp, modifier = Modifier.fillMaxWidth(),
                textAlign = androidx.compose.ui.text.style.TextAlign.Center)
            if (d != null) {
                Spacer(Modifier.height(8.dp))
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Chip("S(t) " + (d.sCons.lastOrNull()?.v?.let { "%+.3f".format(it) } ?: "–"))
                    val n = d.eventos.count { it.tipo == "ingesta" }
                    Chip(if (n > 0) "🍔 $n ingesta(s)" else "sin ingestas")
                    if (d.eventos.any { it.tipo == "alba" }) Chip("🌅 alba")
                }
                Spacer(Modifier.height(6.dp))
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Chip("👣 ${d.pasosHoy} pasos hoy")
                    if (d.ejerciciosHoy.isNotEmpty()) Chip("🏃 " + d.ejerciciosHoy.joinToString(" · ") {
                        "${hhmm(tiempo(it.optString("inicio")))} ${it.optInt("minutos")}′"
                    })
                    if (d.dormido) Chip("😴 horario de sueño")
                }
            }
        }
        datos?.let { dd -> TarjetaTir(dd.tir) }
        Row(Modifier.padding(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(3, 12, 24).forEach { h ->
                FilterChip(selected = horas == h, onClick = { horas = h }, label = { Text("$h h") })
            }
        }
        if (d != null) {
            val x0 = d.actual.minOfOrNull { it.t }
            var verModelo by remember { mutableStateOf(false) }
            TarjetaGrafico("Glucosa", derecha = {
                FilterChip(selected = verModelo, onClick = { verModelo = !verModelo }, label = { Text("modelo") })
            }) {
                Grafico(
                    series = listOfNotNull(
                        Serie(d.actual, AZUL, 3.5f),
                        Serie(d.historial.filter { x0 == null || it.t >= x0 }, AZUL, 3.5f),
                        // con "modelo": la señal de 15 min unida, para ver la distancia al modelo (también de 15 min)
                        if (verModelo) Serie(d.historial.filter { x0 == null || it.t >= x0 }, TEXTO.copy(alpha = 0.85f), 1.8f, conPuntos = true) else null,
                        if (verModelo) Serie(d.modelo.map { Punto(it.t, it.g) }, VERDE, 2f, punteada = true) else null,
                        // modelo de 1 min: sigue la verde desde donde termina el de 15 min hasta ahora
                        if (verModelo) d.modelo.maxOfOrNull { it.t }.let { fin ->
                            Serie(d.modelo1.filter { fin == null || it.t >= fin }, VERDE, 1.5f, punteada = true) } else null,
                        // pronostico del modelo de 15 min con la S estimada: sigue su propia trayectoria
                        if (verModelo) Serie(d.pronostico15, VERDE, 2f, punteada = true) else null,
                        if (verModelo) Serie(d.pronostico0, MUDO.copy(alpha = 0.6f), 1.5f, punteada = true) else null,
                        Serie(d.pronostico.map { Punto(it.t, it.g) }, NEUTRO.copy(alpha = 0.75f), 2.5f, punteada = true),
                    ),
                    bandas = if (verModelo) listOf(
                        BandaSerie(d.modelo.map { it.t }, d.modelo.map { it.lo }, d.modelo.map { it.hi }, VERDE.copy(alpha = 0.16f)),
                    ) else emptyList(),
                    xMax = listOfNotNull(d.pronostico.maxOfOrNull { it.t },
                        if (verModelo) d.pronostico15.maxOfOrNull { it.t } else null).maxOrNull() ?: d.actual.maxOfOrNull { it.t },
                    franjas = franjasDe(d),
                    marcas = d.comidas.map { Marca(it.t, "🍽️", it.hc?.let { h -> "${h.toInt()} g HC" } ?: "", NARANJA) },
                    xMin = x0, yMin = 40.0, rangoVerde = 70.0 to 180.0, alto = 380.dp,
                    lineasH = listOf(70.0 to ROJO.copy(alpha = 0.7f), 180.0 to NARANJA.copy(alpha = 0.7f)),
                )
                Leyenda(listOfNotNull(AZUL to "glucosa", NEUTRO.copy(alpha = 0.75f) to "pronóstico 2 h",
                    if (verModelo) VERDE to "modelo (15′, 1′ y pronóstico 15′)" else null, if (verModelo) MUDO.copy(alpha = 0.6f) to "con S=0" else null))
                d.pronostico.getOrNull(29)?.let { p30 ->
                    val p60 = d.pronostico.getOrNull(59) ?: d.pronostico.last()
                    val p120 = d.pronostico.last()
                    val h = (d.pronostico.size + 30) / 60
                    Text("+30′ ≈ ${p30.g.toInt()} · +1 h ≈ ${p60.g.toInt()} · +$h h ≈ ${p120.g.toInt()} mg/dL",
                        color = TEXTO, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(horizontal = 8.dp))
                    Text("Pronóstico experimental: no decidir dosis con esto.", color = MUDO, fontSize = 12.sp,
                        modifier = Modifier.padding(horizontal = 8.dp))
                }
            }
            TarjetaGrafico("Forzamiento S(t)") {
                val cian = if (Tema.claro.value) Color(0xFF00838F) else Color(0xFF4DD0E1)
                var verTesis by remember { mutableStateOf(false) }
                val ultimoC = d.sCons.lastOrNull()
                val s1 = d.s1.filter { x0 == null || it.t >= x0 }
                Grafico(
                    series = listOfNotNull(
                        Serie(s1, ROJO, 3f),
                        Serie(d.sRed.map { Punto(it.t, it.g) }, cian, 2.5f),
                        Serie(d.sFut, cian, 2f, punteada = true),
                        if (verTesis) Serie(d.sCons, NARANJA, 1.6f, conPuntos = true) else null,
                        if (verTesis) Serie(listOfNotNull(ultimoC) + d.sProv, NARANJA, 1.6f, punteada = true) else null,
                    ),
                    bandas = listOf(BandaSerie(d.sRed.map { it.t }, d.sRed.map { it.lo }, d.sRed.map { it.hi }, cian.copy(alpha = 0.18f))),
                    franjas = franjasDe(d), xMin = x0,
                    xMax = d.pronostico.maxOfOrNull { it.t } ?: d.actual.maxOfOrNull { it.t },
                    lineasH = listOf(0.0 to TEXTO.copy(alpha = 0.35f)), alto = 300.dp,
                )
                Leyenda(listOfNotNull(ROJO to "S(t) 1′", cian to "red / S pronosticada (punteada)",
                    if (verTesis) NARANJA to "tesis 15′" else null))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    FilterChip(selected = verTesis, onClick = { verTesis = !verTesis }, label = { Text("ver S 15′ (tesis)") })
                    Spacer(Modifier.width(8.dp))
                    Text(if (d.sRed.isEmpty()) "sin red aún: S se extrapola (decae a 0 en ~30′)" else "la S punteada es la que usa el modelo",
                        color = MUDO, fontSize = 12.sp)
                }
            }
            if (d.pasosHora.isNotEmpty()) Tarjeta("👣 Pasos por hora") {
                Grafico(listOf(Serie(d.pasosHora, VERDE, 2f, conPuntos = true)), xMin = x0,
                    xMax = d.actual.maxOfOrNull { it.t }, yMin = 0.0, alto = 120.dp)
            }
            d.parametros1?.let { p ->
                Tarjeta("Langevin a 1 minuto + pronóstico") {
                    Row(horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                        Param("α", p.num("alpha")?.let { "%.4f".format(it) })
                        Param("τ_d", p.num("tau_d")?.let { "%.0f′".format(it) })
                        Param("k_f", p.num("k_f")?.let { "%.2f".format(it) })
                        Param("ρ", p.num("rho")?.let { "%.2f".format(it) })
                        Param("RMSE", p.num("rmse_1min")?.let { "%.0f".format(it) })
                    }
                    val errs = listOf(15, 30, 60, 120).mapNotNull { h ->
                        p.num("mae_${h}min")?.let { v ->
                            val r = p.num("mae_${h}min_red"); val z = p.num("mae_${h}min_s0")
                            "+$h′: ${v.toInt()}" + if (r != null && z != null) " (red ${r.toInt()} / S=0 ${z.toInt()})" else ""
                        }
                    }
                    Text(if (errs.isEmpty()) "Error del pronóstico: se mide cuando lleguen los datos reales."
                         else "Error medio del pronóstico (mg/dL) " + errs.joinToString(" · "), color = MUDO, fontSize = 12.sp)
                }
            }
            d.parametros?.let { p ->
                Tarjeta("Modelo de Langevin (θ actual)") {
                    Row(horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                        Param("α", p.num("alpha")?.let { "%.4f".format(it) })
                        Param("τ_d", p.num("tau_d")?.let { "%.0f′".format(it) })
                        Param("k_f", p.num("k_f")?.let { "%.2f".format(it) })
                        Param("β_n", p.num("beta_n")?.let { "%.2f".format(it) })
                        Param("ρ", p.num("rho")?.let { "%.2f".format(it) })
                    }
                    Text("${p.optString("estado")} · n=${p.optString("n_buffer")} muestras", color = MUDO, fontSize = 12.sp)
                }
            }
        }
    }
}

@Composable
fun Chip(t: String) {
    Text(t, color = MUDO, fontSize = 13.sp,
        modifier = Modifier.border(1.dp, BORDE, RoundedCornerShape(50)).padding(horizontal = 10.dp, vertical = 4.dp))
}

@Composable
fun Param(n: String, v: String?) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(n, color = MUDO, fontSize = 12.sp)
        Text(v ?: "–", color = TEXTO, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
fun Leyenda(items: List<Pair<Color, String>>) {
    Row(Modifier.padding(top = 6.dp).horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        items.forEach { (c, t) ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("━━", color = c, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                Spacer(Modifier.width(4.dp))
                Text(t, color = MUDO, fontSize = 12.sp)
            }
        }
    }
}


/** Medidor semicircular 40-300 mg/dL (rojo <70, verde 70-180, naranja 180-250, rojo >250) con aguja,
 *  valor grande y flecha + texto de tendencia debajo. */
@Composable
fun Medidor(g: Double?, tendencia: String?) {
    val tramos = listOf(40.0 to 70.0 to ROJO, 70.0 to 180.0 to VERDE, 180.0 to 250.0 to NARANJA, 250.0 to 300.0 to ROJO)
    fun ang(v: Double) = 180.0 * ((v.coerceIn(40.0, 300.0) - 40.0) / 260.0)   // 0 = izquierda, 180 = derecha
    val aguja = TEXTO
    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        androidx.compose.foundation.Canvas(Modifier.fillMaxWidth(0.85f).height(150.dp)) {
            val grosor = 30.dp.toPx()
            val r = minOf(size.width / 2f, size.height) - grosor / 2f - 2f
            val c = androidx.compose.ui.geometry.Offset(size.width / 2f, size.height - 4f)
            val tl = androidx.compose.ui.geometry.Offset(c.x - r, c.y - r)
            val tam = androidx.compose.ui.geometry.Size(2 * r, 2 * r)
            tramos.forEach { (rango, col) ->
                val a0 = 180f + ang(rango.first).toFloat(); val barrido = (ang(rango.second) - ang(rango.first)).toFloat()
                drawArc(col, a0, barrido, false, tl, tam, style = androidx.compose.ui.graphics.drawscope.Stroke(grosor))
            }
            if (g != null) {
                val a = Math.toRadians(180.0 + ang(g))
                fun p(rr: Float, da: Double = 0.0) = androidx.compose.ui.geometry.Offset(
                    (c.x + rr * kotlin.math.cos(a + da)).toFloat(), (c.y + rr * kotlin.math.sin(a + da)).toFloat())
                val punta = p(r + grosor / 2f + 4f)
                val camino = androidx.compose.ui.graphics.Path().apply {
                    moveTo(punta.x, punta.y)
                    val b1 = p(r - grosor * 0.9f, 0.09); val b2 = p(r - grosor * 0.9f, -0.09)
                    lineTo(b1.x, b1.y); lineTo(b2.x, b2.y); close()
                }
                drawPath(camino, aguja)
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(g?.toInt()?.toString() ?: "–", fontSize = 56.sp, fontWeight = FontWeight.Bold,
                color = g?.let { colorGlucosa(it) } ?: TEXTO)
            Text(" mg/dL ", fontSize = 18.sp, color = MUDO)
            Text(tendencia?.let { FLECHAS[it] } ?: "", fontSize = 44.sp, fontWeight = FontWeight.Bold, color = TEXTO)
        }
        Text(
            listOfNotNull(
                g?.let { when { it < 70 -> "Glucosa baja"; it > 250 -> "Glucosa muy alta"; it > 180 -> "Glucosa alta"; else -> "En rango" } },
                tendencia?.let { TENDENCIA_TXT[it] },
            ).joinToString(" · "),
            fontSize = 20.sp, fontWeight = FontWeight.SemiBold, color = g?.let { colorGlucosa(it) } ?: TEXTO,
        )
    }
}


/** Tiempo en rango como en la tesis (serie de 15 min), compacto: una linea por periodo. */
@Composable
fun TarjetaTir(t: JSONObject) {
    val periodos = listOf("hoy" to "Hoy", "24h" to "24 h", "7d" to "7 d").mapNotNull { (k, n) -> t.optJSONObject(k)?.let { n to it } }
    if (periodos.isEmpty()) return
    Tarjeta("En rango 70–180") {
        periodos.forEach { (n, m) ->
            val tbr = m.optDouble("TBR"); val tir = m.optDouble("TIR"); val tar = m.optDouble("TAR"); val t250 = m.optDouble("TAR250")
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(vertical = 2.dp)) {
                Text(n, color = MUDO, fontSize = 13.sp, modifier = Modifier.width(40.dp))
                Row(Modifier.weight(1f).height(10.dp).clip(RoundedCornerShape(5.dp))) {
                    listOf(tbr to ROJO, tir to VERDE, (tar - t250).coerceAtLeast(0.0) to NARANJA, t250 to Color(0xFFE8443A))
                        .filter { it.first > 0.05 }
                        .forEach { (v, c) -> Box(Modifier.weight(v.toFloat()).fillMaxSize().background(c)) }
                }
                Text("${tir.toInt()} %", color = if (tir >= 70) VERDE else if (tir >= 50) NARANJA else ROJO,
                    fontSize = 16.sp, fontWeight = FontWeight.Bold, modifier = Modifier.width(56.dp),
                    textAlign = androidx.compose.ui.text.style.TextAlign.End)
            }
        }
    }
}
