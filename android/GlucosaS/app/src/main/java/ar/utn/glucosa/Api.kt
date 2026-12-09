package ar.utn.glucosa

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant
import java.time.OffsetDateTime

/** Comunicacion con el servidor de la PC (app_comidas.py, puerto 8766). */
object Api {
    private const val PREFS = "glucosa"
    private const val CLAVE_URL = "servidor"          // en casa (wifi)
    private const val CLAVE_REMOTA = "servidor_remoto" // fuera de casa (Tailscale)
    private const val CLAVE_ACTIVA = "servidor_activo"

    private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun servidor(ctx: Context): String = prefs(ctx).getString(CLAVE_URL, "http://192.168.0.10:8766") ?: ""
    fun servidorRemoto(ctx: Context): String = prefs(ctx).getString(CLAVE_REMOTA, "") ?: ""
    /** Direccion que respondio la ultima vez ("casa" o "afuera"). */
    fun activo(ctx: Context): String = prefs(ctx).getString(CLAVE_ACTIVA, "casa") ?: "casa"

    fun guardarServidor(ctx: Context, url: String) {
        prefs(ctx).edit().putString(CLAVE_URL, url.trim().trimEnd('/')).apply()
    }

    fun guardarServidorRemoto(ctx: Context, url: String) {
        prefs(ctx).edit().putString(CLAVE_REMOTA, url.trim().trimEnd('/')).apply()
    }

    private fun candidatos(ctx: Context): List<Pair<String, String>> {
        val casa = "casa" to servidor(ctx)
        val afuera = "afuera" to servidorRemoto(ctx)
        val l = if (activo(ctx) == "afuera") listOf(afuera, casa) else listOf(casa, afuera)
        return l.filter { it.second.isNotBlank() }
    }

    private fun conectar(base: String, ruta: String, cuerpo: JSONObject?, conectarMs: Int, timeoutMs: Int): String {
        val con = URL(base + ruta).openConnection() as HttpURLConnection
        con.connectTimeout = conectarMs
        con.readTimeout = timeoutMs
        if (cuerpo != null) {
            con.requestMethod = "POST"
            con.doOutput = true
            con.setRequestProperty("Content-Type", "application/json")
            con.outputStream.use { it.write(cuerpo.toString().toByteArray()) }
        }
        val codigo = con.responseCode
        val texto = (if (codigo in 200..299) con.inputStream else con.errorStream)
            ?.bufferedReader()?.use { it.readText() } ?: ""
        con.disconnect()
        if (codigo !in 200..299) throw ErrorServidor("HTTP $codigo: ${texto.take(200)}")
        return texto
    }

    /** Error que devolvio el servidor (no es un problema de red: no se prueba la otra direccion). */
    class ErrorServidor(msg: String) : RuntimeException(msg)

    /** Prueba primero la direccion que funciono la ultima vez y, si no conecta, la otra. */
    private suspend fun pedir(ctx: Context, ruta: String, cuerpo: JSONObject? = null, timeoutMs: Int = 30000): String =
        withContext(Dispatchers.IO) {
            val lista = candidatos(ctx)
            if (lista.isEmpty()) throw RuntimeException("Configurá la dirección de la PC en la pestaña PC")
            var ultimo: Exception? = null
            for ((nombre, base) in lista) {
                try {
                    // Tailscale por datos móviles puede tardar varios segundos en armar el túnel (relé DERP)
                    val espera = if (nombre == "afuera") 12000 else if (lista.size > 1) 3000 else 6000
                    val r = conectar(base, ruta, cuerpo, espera, timeoutMs)
                    prefs(ctx).edit().putString(CLAVE_ACTIVA, nombre).apply()
                    return@withContext r
                } catch (e: ErrorServidor) {
                    throw e
                } catch (e: Exception) {
                    ultimo = e
                }
            }
            throw RuntimeException("No responde la PC (${lista.joinToString(" ni ") { it.second }}): ${ultimo?.message}")
        }

    suspend fun datos(ctx: Context, horas: Int): Datos = Datos.de(JSONObject(pedir(ctx, "/api/datos?horas=$horas")))
    suspend fun foto(ctx: Context, jpegBase64: String): JSONObject =
        JSONObject(pedir(ctx, "/api/foto", JSONObject().put("imagen", "data:image/jpeg;base64,$jpegBase64"), 90000))
    suspend fun texto(ctx: Context, texto: String): JSONObject =
        JSONObject(pedir(ctx, "/api/texto", JSONObject().put("texto", texto), 60000))
    suspend fun predecir(ctx: Context, macros: JSONObject): Prediccion =
        Prediccion.de(JSONObject(pedir(ctx, "/api/predecir", macros, 60000)))
    suspend fun guardar(ctx: Context, comida: JSONObject): JSONObject = JSONObject(pedir(ctx, "/api/comida", comida))
    suspend fun frecuentes(ctx: Context): JSONObject = JSONObject(pedir(ctx, "/api/comidas/frecuentes", null, 15000))
    suspend fun editarComida(ctx: Context, cambios: JSONObject): JSONObject = JSONObject(pedir(ctx, "/api/comida/editar", cambios))
    suspend fun perfil(ctx: Context): JSONObject = JSONObject(pedir(ctx, "/api/perfil"))
    suspend fun guardarPerfil(ctx: Context, p: JSONObject): JSONObject = JSONObject(pedir(ctx, "/api/perfil", p))
    suspend fun ejercicio(ctx: Context, e: JSONObject): JSONObject = JSONObject(pedir(ctx, "/api/ejercicio", e))
    suspend fun estadoHa(ctx: Context): String = pedir(ctx, "/api/ha", null, 15000)
    suspend fun caminata(ctx: Context, c: JSONObject): JSONObject = JSONObject(pedir(ctx, "/api/caminata", c, 60000))
    suspend fun nfc(ctx: Context, d: JSONObject): JSONObject = JSONObject(pedir(ctx, "/api/nfc", d, 60000))
    suspend fun balanza(ctx: Context, d: JSONObject): JSONObject = JSONObject(pedir(ctx, "/api/balanza", d, 30000))
    suspend fun balanzaResumen(ctx: Context): JSONObject = JSONObject(pedir(ctx, "/api/balanza", null, 15000))

    /** Direccion de la PC que respondio la ultima vez (para abrir paginas en el WebView). */
    /** Con el wifi de casa, pide a la PC su dirección de Tailscale y la guarda como "fuera de casa".
     *  Así la app sabe adónde ir cuando no hay wifi, sin tener que escribirla a mano. */
    suspend fun sincronizarTailscale(ctx: Context): Unit = withContext(Dispatchers.IO) {
        try {
            val o = JSONObject(conectar(servidor(ctx), "/api/estado", null, 3000, 10000))
            val t = o.optString("tailscale", "")
            if (t.startsWith("http") && t != servidorRemoto(ctx)) guardarServidorRemoto(ctx, t)
        } catch (_: Exception) { }
        Unit
    }

    fun baseActiva(ctx: Context): String = if (activo(ctx) == "afuera") servidorRemoto(ctx) else servidor(ctx)

    suspend fun pasos(ctx: Context, muestras: JSONArray): JSONObject =
        JSONObject(pedir(ctx, "/api/pasos", JSONObject().put("muestras", muestras)))
}

// ----------------------------------------------------------------- modelos de datos
fun tiempo(s: String?): Long = try {
    if (s.isNullOrBlank()) 0L else OffsetDateTime.parse(s.replace(" ", "T").let {
        if (it.endsWith("Z") || it.contains('+') || it.lastIndexOf('-') > 9) it else it + "Z"
    }).toInstant().toEpochMilli()
} catch (e: Exception) {
    try { Instant.parse(s).toEpochMilli() } catch (e2: Exception) { 0L }
}

fun JSONObject.num(k: String): Double? =
    if (!has(k) || isNull(k)) null else optString(k).toDoubleOrNull() ?: optDouble(k).takeIf { !it.isNaN() }

data class Punto(val t: Long, val v: Double)
data class Banda(val t: Long, val g: Double, val lo: Double, val hi: Double)
data class Evento(val tipo: String, val a: Long, val b: Long, val cat: String, val estado: String,
                  val dg: Double?, val q: Double?)
data class Ejercicio(val a: Long, val b: Long, val act: String)
data class ComidaMarca(val t: Long, val desc: String, val hc: Double?)
data class MiComida(val id: String, val t: Long, val desc: String, val hc: String, val p: String, val g: String,
                    val fibra: String, val kcal: String,
                    val faltaMin: Int, val estado: String, val g0: Double?, val realDg: List<Double>?,
                    val predG: List<Double>?, val contexto: String = "", val escenario: String = "")

data class Datos(
    val actual: List<Punto>, val tendencia: String, val historial: List<Punto>,
    val sCons: List<Punto>, val sProv: List<Punto>, val modelo: List<Banda>,
    val eventos: List<Evento>, val comidas: List<ComidaMarca>,
    val parametros: JSONObject?, val aprendizaje: JSONObject, val misComidas: List<MiComida>,
    val pasosHoy: Int, val pasosHora: List<Punto>, val ejerciciosHoy: List<JSONObject>, val dormido: Boolean,
    val modelo1: List<Punto>, val pronostico: List<Banda>, val parametros1: JSONObject?,
    val s1: List<Punto>, val sRed: List<Banda>, val pronostico0: List<Punto>, val sFut: List<Punto>, val ejercicios: List<Ejercicio>, val tir: JSONObject,
    val aprendizajeEj: JSONObject = JSONObject(),
    val evaluacion: JSONObject = JSONObject(),
    val pronostico15: List<Punto> = emptyList(),
) {
    companion object {
        private fun arr(o: JSONObject, k: String): List<JSONObject> {
            val a = o.optJSONArray(k) ?: JSONArray()
            return (0 until a.length()).map { a.getJSONObject(it) }
        }

        private fun lista(a: JSONArray?): List<Double>? =
            a?.let { x -> (0 until x.length()).map { x.optDouble(it) } }

        fun de(o: JSONObject): Datos {
            val actualJ = arr(o, "actual")
            val s = arr(o, "s")
            val par = arr(o, "parametros")
            val act = o.optJSONObject("actividad") ?: JSONObject()
            return Datos(
                actual = actualJ.mapNotNull { r -> r.num("g")?.let { Punto(tiempo(r.optString("t")), it) } },
                tendencia = actualJ.lastOrNull()?.optString("tr") ?: "",
                historial = arr(o, "historial").mapNotNull { r -> r.num("g")?.let { Punto(tiempo(r.optString("t")), it) } },
                sCons = s.filter { !it.optBoolean("p") }.mapNotNull { r -> r.num("s")?.let { Punto(tiempo(r.optString("t")), it) } },
                sProv = s.filter { it.optBoolean("p") }.mapNotNull { r -> r.num("s")?.let { Punto(tiempo(r.optString("t")), it) } },
                modelo = arr(o, "modelo").mapNotNull { r ->
                    val g = r.num("g"); val lo = r.num("lo"); val hi = r.num("hi")
                    if (g != null && lo != null && hi != null) Banda(tiempo(r.optString("t")), g, lo, hi) else null
                },
                eventos = arr(o, "eventos").map {
                    Evento(it.optString("tipo"), tiempo(it.optString("a")), tiempo(it.optString("b")),
                        it.optString("cat"), it.optString("estado"), it.num("dg"), it.num("q"))
                },
                comidas = arr(o, "comidas").map { ComidaMarca(tiempo(it.optString("t")), it.optString("d"), it.num("hc")) },
                parametros = par.lastOrNull(),
                aprendizaje = o.optJSONObject("aprendizaje") ?: JSONObject(),
                misComidas = arr(o, "mis_comidas").map {
                    MiComida(it.optString("id"), tiempo(it.optString("t")), it.optString("descripcion"),
                        it.optString("hc"), it.optString("p"), it.optString("g"),
                        it.optString("fibra"), it.optString("kcal"), it.optInt("falta_min"),
                        it.optString("estado"), it.num("g0"), lista(it.optJSONArray("real_dg")),
                        lista(it.optJSONObject("prediccion")?.optJSONArray("g")),
                        it.optString("contexto"), it.optString("escenario"))
                },
                pasosHoy = act.optInt("pasos_hoy"),
                pasosHora = arr(act, "pasos_por_hora").map { Punto(tiempo(it.optString("t")), it.optDouble("pasos")) },
                ejerciciosHoy = arr(act, "ejercicios_hoy"),
                dormido = act.optBoolean("dormido_ahora"),
                modelo1 = arr(o, "modelo1").mapNotNull { r -> r.num("g")?.let { Punto(tiempo(r.optString("t")), it) } },
                pronostico = arr(o, "pronostico").mapNotNull { r ->
                    val g = r.num("g"); val lo = r.num("lo"); val hi = r.num("hi")
                    if (g != null && lo != null && hi != null) Banda(tiempo(r.optString("t")), g, lo, hi) else null
                },
                tir = o.optJSONObject("tir") ?: JSONObject(),
                aprendizajeEj = o.optJSONObject("aprendizaje_ejercicio") ?: JSONObject(),
                evaluacion = o.optJSONObject("evaluacion") ?: JSONObject(),
                pronostico15 = arr(o, "pronostico15").mapNotNull { r -> r.num("g")?.let { Punto(tiempo(r.optString("t")), it) } },
                ejercicios = arr(o, "ejercicios").map { Ejercicio(tiempo(it.optString("a")), tiempo(it.optString("b")), it.optString("act")) },
                sFut = arr(o, "pronostico").mapNotNull { r -> r.num("s")?.let { Punto(tiempo(r.optString("t")), it) } },
                pronostico0 = arr(o, "pronostico").mapNotNull { r -> r.num("g0")?.let { Punto(tiempo(r.optString("t")), it) } },
                parametros1 = o.optJSONObject("parametros1"),
                s1 = arr(o, "s1").mapNotNull { r -> r.num("s")?.let { Punto(tiempo(r.optString("t")), it) } },
                sRed = arr(o, "s_red").mapNotNull { r ->
                    val v = r.num("s"); val lo = r.num("lo"); val hi = r.num("hi")
                    if (v != null && lo != null && hi != null) Banda(tiempo(r.optString("t")), v, lo, hi) else null
                },
            )
        }
    }
}

data class Parecida(val desc: String, val distancia: Double, val dg: List<Double>)

data class Prediccion(
    val tMin: List<Double>, val g0: Double, val g: List<Double>, val lo: List<Double>, val hi: List<Double>,
    val aPriori: List<Double>, val pico: Double, val picoMin: Int, val minSobre180: Int,
    val nEpisodios: Int, val modo: String, val confianza: String, val parecidas: List<Parecida>,
    val json: JSONObject,
) {
    companion object {
        private fun l(o: JSONObject, k: String): List<Double> {
            val a = o.optJSONArray(k) ?: JSONArray()
            return (0 until a.length()).map { a.optDouble(it) }
        }

        fun de(o: JSONObject): Prediccion {
            val par = o.optJSONArray("parecidas") ?: JSONArray()
            return Prediccion(
                l(o, "t_min"), o.optDouble("g0"), l(o, "g"), l(o, "lo"), l(o, "hi"), l(o, "a_priori"),
                o.optDouble("pico_mg_dl"), o.optInt("pico_min"), o.optInt("min_sobre_180"),
                o.optInt("n_episodios"), o.optString("modo"), o.optString("confianza"),
                (0 until par.length()).map { i ->
                    val p = par.getJSONObject(i)
                    Parecida(p.optString("descripcion"), p.optDouble("distancia"), l(p, "dg"))
                }, o,
            )
        }
    }
}
