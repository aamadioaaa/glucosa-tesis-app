package ar.utn.glucosa

import android.graphics.Paint
import android.graphics.Typeface
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.pow

data class Serie(val puntos: List<Punto>, val color: Color, val ancho: Float = 2.5f,
                 val punteada: Boolean = false, val conPuntos: Boolean = false, val sinLinea: Boolean = false)
data class BandaSerie(val t: List<Long>, val lo: List<Double>, val hi: List<Double>, val color: Color)
data class Franja(val a: Long, val b: Long, val color: Color, val icono: String, val etiqueta: String,
                  val tenue: Boolean = false)
data class Marca(val t: Long, val icono: String, val etiqueta: String, val color: Color)

private val HORA = DateTimeFormatter.ofPattern("HH:mm").withZone(ZoneId.systemDefault())
fun hhmm(ms: Long): String = HORA.format(Instant.ofEpochMilli(ms))

private fun paso(rango: Double, n: Int = 4): Double {
    val bruto = rango / n
    val mag = 10.0.pow(floor(log10(bruto)))
    val r = bruto / mag
    return mag * when { r < 1.5 -> 1.0; r < 3 -> 2.0; r < 7 -> 5.0; else -> 10.0 }
}

@Composable
fun Grafico(
    series: List<Serie>,
    modifier: Modifier = Modifier,
    bandas: List<BandaSerie> = emptyList(),
    franjas: List<Franja> = emptyList(),
    marcas: List<Marca> = emptyList(),
    xMin: Long? = null, xMax: Long? = null,
    yMin: Double? = null, yMax: Double? = null,
    rangoVerde: Pair<Double, Double>? = null,
    lineasH: List<Pair<Double, Color>> = emptyList(),
    etiquetaX: (Long) -> String = ::hhmm,
    alto: Dp = 220.dp,
) {
    val todosX = series.flatMap { s -> s.puntos.map { it.t } } + bandas.flatMap { it.t }
    val todosY = series.flatMap { s -> s.puntos.map { it.v } } + bandas.flatMap { it.lo + it.hi }
    if (todosX.isEmpty()) return
    val x0 = xMin ?: todosX.min()
    val x1 = (xMax ?: todosX.max()).let { if (it == x0) it + 1 else it }
    var y0 = yMin ?: todosY.min()
    var y1 = yMax ?: todosY.max()
    if (rangoVerde != null && yMin == null) { y0 = minOf(y0, rangoVerde.first - 10); y1 = maxOf(y1, rangoVerde.second + 10) }
    val margen = (y1 - y0).let { if (it < 1e-9) 1.0 else it } * 0.08
    if (yMin == null) y0 -= margen
    if (yMax == null) y1 += margen

    Canvas(modifier.fillMaxWidth().height(alto)) {
        val texto = Paint().apply { color = MUDO.toArgb(); textSize = 11.sp.toPx(); isAntiAlias = true }
        val textoY = Paint(texto).apply { textAlign = Paint.Align.RIGHT }
        // margen izquierdo justo para las etiquetas del eje vertical (pegadas al grafico)
        val pEje = paso(y1 - y0)
        val fmtY: (Double) -> String = { v -> if (abs(pEje) < 1) "%.2f".format(v) else "%.0f".format(v) }
        val anchoEtq = generateSequence(ceil(y0 / pEje) * pEje) { it + pEje }.takeWhile { it <= y1 }
            .maxOfOrNull { textoY.measureText(fmtY(it)) } ?: 0f
        val izq = anchoEtq + 8.dp.toPx(); val der = 6.dp.toPx(); val arr = 8.dp.toPx(); val abj = 13.sp.toPx() * 2f
        val w = size.width - izq - der; val h = size.height - arr - abj
        fun px(t: Long) = izq + ((t - x0).toFloat() / (x1 - x0).toFloat()) * w
        fun py(v: Double) = arr + (1f - ((v - y0) / (y1 - y0)).toFloat()) * h
        val emoji = Paint().apply { textSize = 18.sp.toPx(); textAlign = Paint.Align.CENTER; isAntiAlias = true }

        // rango 70-180 y grilla
        rangoVerde?.let { (lo, hi) ->
            val a = py(hi).coerceIn(arr, arr + h); val b = py(lo).coerceIn(arr, arr + h)
            drawRect(VERDE.copy(alpha = if (Tema.claro.value) 0.16f else 0.14f), Offset(izq, a), Size(w, b - a))
        }
        val p = paso(y1 - y0)
        var yt = ceil(y0 / p) * p
        while (yt <= y1) {
            val yy = py(yt)
            drawLine(TEXTO.copy(alpha = 0.16f), Offset(izq, yy), Offset(izq + w, yy), 1.5f)
            drawIntoCanvas { it.nativeCanvas.drawText(fmtY(yt), izq - 4.dp.toPx(), yy + 4.dp.toPx(), textoY) }
            yt += p
        }
        for (i in 0..3) {
            val t = x0 + (x1 - x0) * i / 3
            val xx = px(t)
            val etq = etiquetaX(t)
            val ancho = texto.measureText(etq)
            drawIntoCanvas { it.nativeCanvas.drawText(etq, (xx - ancho / 2).coerceIn(izq, izq + w - ancho), size.height - 4f, texto) }
        }
        lineasH.forEach { (v, c) ->
            if (v in y0..y1) drawLine(c, Offset(izq, py(v)), Offset(izq + w, py(v)), 2f,
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(10f, 8f)))
        }
        // franjas de eventos
        franjas.forEach { f ->
            val a = px(f.a).coerceIn(izq, izq + w); val b = px(f.b).coerceIn(izq, izq + w)
            if (b > a) {
                drawRect(f.color.copy(alpha = if (f.tenue) 0.07f else 0.15f), Offset(a, arr), Size(b - a, h))
                drawLine(f.color.copy(alpha = 0.7f), Offset(a, arr), Offset(a, arr + h), 2f)
                drawIntoCanvas { c ->
                    emoji.alpha = if (f.tenue) 140 else 255
                    c.nativeCanvas.drawText(f.icono, (a + b) / 2, arr + 22.dp.toPx(), emoji)
                }
            }
        }
        // bandas
        bandas.forEach { bnd ->
            if (bnd.t.size > 1) {
                val camino = Path()
                bnd.t.indices.forEach { i -> val xx = px(bnd.t[i]); val yy = py(bnd.hi[i]); if (i == 0) camino.moveTo(xx, yy) else camino.lineTo(xx, yy) }
                bnd.t.indices.reversed().forEach { i -> camino.lineTo(px(bnd.t[i]), py(bnd.lo[i])) }
                camino.close()
                drawPath(camino, bnd.color)
            }
        }
        // series
        series.forEach { s ->
            val pts = s.puntos.filter { it.t in x0..x1 }
            if (!s.sinLinea && pts.size > 1) {
                val camino = Path()
                pts.forEachIndexed { i, q -> if (i == 0) camino.moveTo(px(q.t), py(q.v)) else camino.lineTo(px(q.t), py(q.v)) }
                drawPath(camino, s.color, style = Stroke(width = s.ancho.dp.toPx(),
                    pathEffect = if (s.punteada) PathEffect.dashPathEffect(floatArrayOf(14f, 10f)) else null))
            }
            if (s.conPuntos || s.sinLinea) pts.forEach { q ->
                drawCircle(Color.White, 3.dp.toPx(), Offset(px(q.t), py(q.v)))
                drawCircle(s.color, 3.dp.toPx(), Offset(px(q.t), py(q.v)), style = Stroke(1.5f))
            }
        }
        // marcas (comidas anotadas)
        marcas.forEach { m ->
            if (m.t in x0..x1) {
                val xx = px(m.t)
                drawLine(m.color, Offset(xx, arr), Offset(xx, arr + h), 3f,
                    pathEffect = PathEffect.dashPathEffect(floatArrayOf(4f, 6f)))
                drawIntoCanvas { c ->
                    emoji.alpha = 255
                    c.nativeCanvas.drawText(m.icono, xx, arr + h - 6.dp.toPx(), emoji)
                    if (m.etiqueta.isNotEmpty()) {
                        val pe = Paint(texto).apply { color = m.color.toArgb(); typeface = Typeface.DEFAULT_BOLD; textAlign = Paint.Align.CENTER }
                        c.nativeCanvas.drawText(m.etiqueta, xx, arr + h - 28.dp.toPx(), pe)
                    }
                }
            }
        }
    }
}
