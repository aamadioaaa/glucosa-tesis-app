package ar.utn.glucosa

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.net.Uri
import android.util.Base64
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.time.Instant

/** Lee la foto, la endereza segun EXIF, la achica a 1280 px y la devuelve como JPEG. */
fun prepararFoto(ctx: Context, uri: Uri): Pair<Bitmap, ByteArray> {
    val opciones = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    ctx.contentResolver.openInputStream(uri).use { BitmapFactory.decodeStream(it, null, opciones) }
    var muestra = 1
    while (maxOf(opciones.outWidth, opciones.outHeight) / (muestra * 2) >= 1280) muestra *= 2
    val bmp0 = ctx.contentResolver.openInputStream(uri).use {
        BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = muestra })
    } ?: throw RuntimeException("No se pudo leer la foto")
    val rot = ctx.contentResolver.openInputStream(uri).use { s ->
        when (s?.let { ExifInterface(it).getAttributeInt(ExifInterface.TAG_ORIENTATION, 1) }) {
            ExifInterface.ORIENTATION_ROTATE_90 -> 90f
            ExifInterface.ORIENTATION_ROTATE_180 -> 180f
            ExifInterface.ORIENTATION_ROTATE_270 -> 270f
            else -> 0f
        }
    }
    val k = minOf(1f, 1280f / maxOf(bmp0.width, bmp0.height))
    val m = Matrix().apply { postScale(k, k); postRotate(rot) }
    val bmp = Bitmap.createBitmap(bmp0, 0, 0, bmp0.width, bmp0.height, m, true)
    val salida = ByteArrayOutputStream()
    bmp.compress(Bitmap.CompressFormat.JPEG, 85, salida)
    return bmp to salida.toByteArray()
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PantallaComer(alGuardar: () -> Unit) {
    val ctx = LocalContext.current
    val alcance = rememberCoroutineScope()
    var foto by remember { mutableStateOf<Bitmap?>(null) }
    var fotoServidor by remember { mutableStateOf("") }
    var texto by remember { mutableStateOf("") }
    var desc by remember { mutableStateOf("") }
    var hc by remember { mutableStateOf("") }
    var prot by remember { mutableStateOf("") }
    var gras by remember { mutableStateOf("") }
    var fib by remember { mutableStateOf("") }
    var kcal by remember { mutableStateOf("") }
    var porcion by remember { mutableDoubleStateOf(1.0) }
    var hora by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var aviso by remember { mutableStateOf<String?>(null) }
    var fuente by remember { mutableStateOf("manual") }
    var estimacion by remember { mutableStateOf<JSONObject?>(null) }
    var ocupado by remember { mutableStateOf(false) }
    var pred by remember { mutableStateOf<Prediccion?>(null) }
    var caminata by remember { mutableDoubleStateOf(0.0) }
    var pesas by remember { mutableDoubleStateOf(0.0) }
    var frecuentes by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var recargarFrec by remember { androidx.compose.runtime.mutableIntStateOf(0) }
    val scroll = rememberScrollState()
    androidx.compose.runtime.LaunchedEffect(recargarFrec) {
        try {
            val a = Api.frecuentes(ctx).optJSONArray("comidas")
            frecuentes = if (a == null) emptyList() else (0 until a.length()).map { a.getJSONObject(it) }
        } catch (_: Exception) { }
    }

    /** Copia una comida anterior al formulario (valores tal como se comió la última vez). */
    fun repetir(r: JSONObject) {
        fun f(k: String) = r.num(k)?.let { if (it % 1.0 == 0.0) "%.0f".format(it) else "%.1f".format(it) } ?: ""
        desc = r.optString("descripcion"); hc = f("carbohidratos_g"); prot = f("proteinas_g")
        gras = f("grasas_g"); fib = f("fibra_g"); kcal = f("calorias_kcal")
        foto = null; fotoServidor = ""; estimacion = null; fuente = "repetida"
        porcion = 1.0; hora = System.currentTimeMillis(); pred = null
        aviso = "Copiada de la última vez. Revisá la hora y la porción y tocá Guardar."
        alcance.launch { scroll.animateScrollTo(scroll.maxValue) }
    }

    fun cargar(r: JSONObject) {
        fuente = r.optString("fuente", "manual")
        if (fuente != "manual") {
            estimacion = r
            if (r.optString("descripcion").isNotBlank()) desc = r.optString("descripcion")
            fun f(k: String) = r.num(k)?.let { "%.0f".format(it) } ?: ""
            hc = f("carbohidratos_g"); prot = f("proteinas_g"); gras = f("grasas_g")
            fib = f("fibra_g"); kcal = f("calorias_kcal")
            aviso = "Estimación automática ($fuente). Revisá y corregí.\n" + r.optString("supuestos")
        } else aviso = "Sin estimación automática: cargá los valores a mano."
        pred = null
    }

    fun conFoto(uri: Uri) {
        ocupado = true; aviso = null
        alcance.launch {
            try {
                val (bmp, jpeg) = withContext(Dispatchers.IO) { prepararFoto(ctx, uri) }
                foto = bmp
                val r = Api.foto(ctx, Base64.encodeToString(jpeg, Base64.NO_WRAP))
                fotoServidor = r.optString("foto")
                cargar(r)
            } catch (e: Exception) { aviso = "No se pudo estimar: ${e.message}" }
            ocupado = false
        }
    }

    val uriCamara = remember {
        val dir = File(ctx.cacheDir, "fotos").apply { mkdirs() }
        FileProvider.getUriForFile(ctx, ctx.packageName + ".fotos", File(dir, "comida.jpg"))
    }
    val camara = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok -> if (ok) conFoto(uriCamara) }
    val galeria = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { u -> if (u != null) conFoto(u) }

    fun macros(): JSONObject {
        fun v(s: String) = s.replace(",", ".").toDoubleOrNull()?.times(porcion)
        return JSONObject().apply {
            v(hc)?.let { put("carbohidratos_g", it) }; v(prot)?.let { put("proteinas_g", it) }
            v(gras)?.let { put("grasas_g", it) }; v(fib)?.let { put("fibra_g", it) }
            v(kcal)?.let { put("calorias_kcal", it) }
            put("hora_comida_utc", Instant.ofEpochMilli(hora).toString())
            put("caminata_min", caminata)
            put("pesas_min", pesas)
        }
    }

    Column(Modifier.verticalScroll(scroll).padding(vertical = 8.dp)) {
        Row(Modifier.padding(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Button(onClick = { camara.launch(uriCamara) }, modifier = Modifier.weight(2f).height(58.dp),
                shape = RoundedCornerShape(16.dp), colors = ButtonDefaults.buttonColors(containerColor = ROJO)) {
                Text("📷 Foto", fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = Color.White)
            }
            OutlinedButton(onClick = { galeria.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                modifier = Modifier.weight(1f).height(58.dp), shape = RoundedCornerShape(16.dp)) { Text("🖼️ Galería") }
        }
        if (frecuentes.isNotEmpty()) Tarjeta("🔁 Repetir una comida") {
            frecuentes.take(8).forEach { r ->
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(vertical = 3.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(r.optString("descripcion"), color = TEXTO, fontSize = 15.sp, maxLines = 2)
                        val hcTxt = r.num("carbohidratos_g")?.let { "%.0f g HC".format(it) } ?: "sin HC"
                        val veces = r.optInt("veces", 1)
                        Text(hcTxt + (if (veces > 1) " · $veces veces" else ""), color = MUDO, fontSize = 12.sp)
                    }
                    OutlinedButton(onClick = { repetir(r) }, enabled = !ocupado) { Text("Repetir") }
                }
            }
        }
        Tarjeta("O describila") {
            OutlinedTextField(texto, { texto = it }, Modifier.fillMaxWidth(),
                placeholder = { Text("Ej.: 2 empanadas de carne y una coca chica") }, minLines = 2)
            Spacer(Modifier.height(8.dp))
            OutlinedButton(enabled = texto.isNotBlank() && !ocupado, onClick = {
                ocupado = true
                alcance.launch {
                    try { foto = null; fotoServidor = ""; cargar(Api.texto(ctx, texto)); if (desc.isBlank()) desc = texto }
                    catch (e: Exception) { aviso = "Error: ${e.message}" }
                    ocupado = false
                }
            }) { Text("✍️ Estimar desde el texto") }
        }
        if (ocupado) Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator(Modifier.height(22.dp)); Text("  Estimando…", color = MUDO)
        }
        Tarjeta("Comida") {
            foto?.let {
                Image(it.asImageBitmap(), null, Modifier.fillMaxWidth().heightIn(max = 260.dp).clip(RoundedCornerShape(12.dp)),
                    contentScale = ContentScale.Crop)
                Spacer(Modifier.height(8.dp))
            }
            aviso?.let {
                Text(it, color = NARANJA, fontSize = 13.sp,
                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp))
                        .padding(vertical = 4.dp))
                Spacer(Modifier.height(6.dp))
            }
            OutlinedTextField(desc, { desc = it }, Modifier.fillMaxWidth(), label = { Text("Descripción") })
            val num = KeyboardOptions(keyboardType = KeyboardType.Decimal)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(hc, { hc = it }, Modifier.weight(1f), label = { Text("HC g") }, keyboardOptions = num, singleLine = true)
                OutlinedTextField(prot, { prot = it }, Modifier.weight(1f), label = { Text("Prot g") }, keyboardOptions = num, singleLine = true)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(gras, { gras = it }, Modifier.weight(1f), label = { Text("Grasa g") }, keyboardOptions = num, singleLine = true)
                OutlinedTextField(fib, { fib = it }, Modifier.weight(1f), label = { Text("Fibra g") }, keyboardOptions = num, singleLine = true)
                OutlinedTextField(kcal, { kcal = it }, Modifier.weight(1f), label = { Text("kcal") }, keyboardOptions = num, singleLine = true)
            }
            Spacer(Modifier.height(8.dp))
            Text("¿Cuánto vas a comer / comiste?", color = MUDO, fontSize = 12.sp)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf(1.0 to "Todo", 0.75 to "3/4", 0.5 to "1/2", 0.25 to "1/4").forEach { (v, t) ->
                    FilterChip(selected = porcion == v, onClick = { porcion = v; pred = null }, label = { Text(t) })
                }
            }
            Text("Hora: ${hhmm(hora)}", color = TEXTO, fontSize = 15.sp, modifier = Modifier.padding(top = 6.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedButton(onClick = { hora -= 15 * 60_000; pred = null }) { Text("−15′") }
                OutlinedButton(onClick = { hora = System.currentTimeMillis(); pred = null }) { Text("Ahora") }
                OutlinedButton(onClick = { hora += 15 * 60_000; pred = null }) { Text("+15′") }
            }
            Text("¿Ejercicio después de comer? (para comparar escenarios)", color = MUDO, fontSize = 12.sp,
                modifier = Modifier.padding(top = 6.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf(0.0 to "No", 15.0 to "15′", 30.0 to "30′", 45.0 to "45′").forEach { (v, t) ->
                    FilterChip(selected = caminata == v && (v > 0 || pesas == 0.0),
                        onClick = { caminata = v; if (v > 0) pesas = 0.0; pred = null },
                        label = { Text(if (v == 0.0) "No" else "🚶 $t") })
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf(30.0 to "30′", 45.0 to "45′").forEach { (v, t) ->
                    FilterChip(selected = pesas == v, onClick = { pesas = if (pesas == v) 0.0 else v; caminata = 0.0; pred = null },
                        label = { Text("🏋️ pesas $t") })
                }
            }
            Spacer(Modifier.height(10.dp))
            Button(enabled = hc.isNotBlank() && !ocupado, modifier = Modifier.fillMaxWidth().height(52.dp),
                colors = ButtonDefaults.buttonColors(containerColor = VIOLETA), onClick = {
                    ocupado = true
                    alcance.launch {
                        try { pred = Api.predecir(ctx, macros()) } catch (e: Exception) { aviso = "Error al predecir: ${e.message}" }
                        ocupado = false
                    }
                }) { Text("🔮 Ver escenario de las próximas 2 h", color = Color.White) }
        }
        pred?.let { TarjetaPrediccion(it) }
        Button(enabled = !ocupado && (hc.isNotBlank() || desc.isNotBlank()),
            modifier = Modifier.fillMaxWidth().padding(12.dp).height(56.dp), shape = RoundedCornerShape(16.dp),
            colors = ButtonDefaults.buttonColors(containerColor = VERDE), onClick = {
                ocupado = true
                alcance.launch {
                    try {
                        val m = macros()
                        val c = JSONObject(m.toString()).apply {
                            put("descripcion", desc); put("porcion", porcion); put("foto", fotoServidor)
                            put("notas", "")
                            put("fuente", if (fuente == "manual") "manual" else "$fuente+revisada")
                            put("estimacion_original", estimacion?.toString() ?: "")
                            val p = pred ?: try { Api.predecir(ctx, m) } catch (e: Exception) { null }
                            if (p != null) put("prediccion", JSONObject().put("g", p.json.optJSONArray("g"))
                                .put("pico_mg_dl", p.pico).put("pico_min", p.picoMin)
                                .put("n_episodios", p.nEpisodios).put("modo", p.modo).toString())
                        }
                        Api.guardar(ctx, c)
                        Toast.makeText(ctx, "Comida guardada. En 2 h la uso para aprender.", Toast.LENGTH_LONG).show()
                        texto = ""; desc = ""; hc = ""; prot = ""; gras = ""; fib = ""; kcal = ""
                        foto = null; fotoServidor = ""; aviso = null; pred = null; estimacion = null
                        porcion = 1.0; hora = System.currentTimeMillis(); caminata = 0.0; pesas = 0.0; fuente = "manual"
                        recargarFrec++
                        alGuardar()
                    } catch (e: Exception) { aviso = "No se pudo guardar: ${e.message}" }
                    ocupado = false
                }
            }) { Text("Guardar comida", fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = Color.White) }
    }
}

@Composable
fun TarjetaPrediccion(p: Prediccion) {
    Tarjeta("Escenario posible (2 h)") {
        val t = p.tMin.map { (it * 60_000).toLong() }
        val parecidas = p.parecidas.map { q -> Serie(t.zip(q.dg).map { (x, v) -> Punto(x, p.g0 + v) }, MUDO.copy(alpha = 0.6f), 1.2f) }
        Grafico(
            series = parecidas + listOf(
                Serie(t.zip(p.aPriori).map { Punto(it.first, it.second) }, NEUTRO.copy(alpha = 0.6f), 1.5f, punteada = true),
                Serie(t.zip(p.g).map { Punto(it.first, it.second) }, VIOLETA, 3f),
            ),
            bandas = listOf(BandaSerie(t, p.lo, p.hi, VIOLETA.copy(alpha = 0.18f))),
            rangoVerde = 70.0 to 180.0, lineasH = listOf(180.0 to NARANJA.copy(alpha = 0.6f)),
            etiquetaX = { "+${it / 60_000}′" }, alto = 220.dp,
        )
        Leyenda(listOf(VIOLETA to "predicción + banda 80 %", NEUTRO.copy(alpha = 0.6f) to "a priori", MUDO to "comidas parecidas"))
        Spacer(Modifier.height(8.dp))
        Text("Pico esperado: ${p.pico.toInt()} mg/dL a los ${p.picoMin} min · ${p.minSobre180} min sobre 180",
            color = TEXTO, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
        val ctx = p.json.optJSONArray("contexto")
        if (ctx != null && ctx.length() > 0) {
            Text("🔀 Se suma a lo que ya estaba en curso:", color = VIOLETA, fontSize = 13.sp,
                fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 4.dp))
            for (i in 0 until ctx.length()) Text("• ${ctx.optString(i)}", color = TEXTO, fontSize = 13.sp)
        }
        val esc = p.json.optJSONArray("escenarios")
        if (esc != null && esc.length() > 1) {
            Text("Escenarios posibles según lo que hagas después:", color = MUDO, fontSize = 12.sp,
                modifier = Modifier.padding(top = 6.dp))
            for (i in 0 until esc.length()) {
                val e = esc.getJSONObject(i)
                val sel = e.optBoolean("elegido")
                Text((if (sel) "▶ " else "   ") + "${e.optString("nombre")}: pico ${e.optInt("pico_mg_dl")} mg/dL a los ${e.optInt("pico_min")}′" +
                        (if (e.optInt("min_sobre_180") > 0) " · ${e.optInt("min_sobre_180")}′ sobre 180" else "") +
                        (if (e.optString("fuente").isNotBlank()) " (${e.optString("fuente")})" else ""),
                    color = if (sel) VERDE else TEXTO, fontSize = 13.sp,
                    fontWeight = if (sel) FontWeight.SemiBold else FontWeight.Normal)
            }
        }
        Text("Partís de ${p.g0.toInt()} mg/dL. Aprendido de ${p.nEpisodios} comida(s) · ${p.modo} · confianza ${p.confianza}",
            color = MUDO, fontSize = 12.sp)
        if (p.parecidas.isNotEmpty())
            Text("Parecidas: " + p.parecidas.joinToString(", ") { it.desc.ifBlank { "(sin descripción)" } },
                color = MUDO, fontSize = 12.sp)
        if (p.nEpisodios < 10)
            Text("Con pocas comidas aprendidas la curva se apoya en el a priori genérico: tomala como orientación, no como decisión.",
                color = NARANJA, fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp))
    }
}
