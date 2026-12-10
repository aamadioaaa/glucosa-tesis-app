package ar.utn.glucosa

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant

val DIAS = listOf("lun", "mar", "mie", "jue", "vie", "sab", "dom")

class EjercicioHabitual(dias: Set<String>, hora: String, minutos: String, actividad: String) {
    var dias by mutableStateOf(dias)
    var hora by mutableStateOf(hora)
    var minutos by mutableStateOf(minutos)
    var actividad by mutableStateOf(actividad)
    fun json(): JSONObject = JSONObject().put("dias", JSONArray(dias.toList())).put("hora", hora)
        .put("minutos", minutos.toDoubleOrNull() ?: 30.0).put("actividad", actividad)
}

@Composable
fun SelectorActividad(actual: String, opciones: List<String>, alElegir: (String) -> Unit) {
    var abierto by remember { mutableStateOf(false) }
    Box {
        OutlinedButton(onClick = { abierto = true }, modifier = Modifier.fillMaxWidth()) {
            Text(actual.ifBlank { "elegir actividad" }, maxLines = 1)
        }
        DropdownMenu(expanded = abierto, onDismissRequest = { abierto = false }) {
            opciones.forEach { o ->
                DropdownMenuItem(text = { Text(o) }, onClick = { alElegir(o); abierto = false })
            }
        }
    }
}

@Composable
fun CampoHora(etiqueta: String, valor: String, modifier: Modifier = Modifier, alCambiar: (String) -> Unit) {
    OutlinedTextField(valor, alCambiar, modifier, label = { Text(etiqueta) }, singleLine = true,
        placeholder = { Text("HH:MM") }, isError = !Regex("^([01]?\\d|2[0-3]):[0-5]\\d$").matches(valor))
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PantallaConfig() {
    val ctx = LocalContext.current
    val alcance = rememberCoroutineScope()
    var url by remember { mutableStateOf(Api.servidor(ctx)) }
    var urlRemota by remember { mutableStateOf(Api.servidorRemoto(ctx)) }
    var estado by remember { mutableStateOf("") }
    var cargado by remember { mutableStateOf(false) }
    var actividades by remember { mutableStateOf(listOf("ejercicio (sin especificar)")) }
    var peso by remember { mutableStateOf("") }
    var altura by remember { mutableStateOf("") }
    var edad by remember { mutableStateOf("") }
    var sexo by remember { mutableStateOf("") }
    var dormir by remember { mutableStateOf("00:00") }
    var despertar by remember { mutableStateOf("06:00") }
    var usarFinde by remember { mutableStateOf(false) }
    var dormirFinde by remember { mutableStateOf("01:00") }
    var despertarFinde by remember { mutableStateOf("08:00") }
    var detectorPersonal by remember { mutableStateOf(true) }
    val habituales = remember { mutableStateListOf<EjercicioHabitual>() }
    var actAhora by remember { mutableStateOf("caminar a paso ligero") }
    var minAhora by remember { mutableStateOf("30") }
    var haceMin by remember { mutableIntStateOf(0) }
    var pasosActivo by remember { mutableStateOf(ServicioPasos.activo(ctx)) }

    suspend fun cargar() {
        try {
            val r = Api.perfil(ctx)
            val p = r.getJSONObject("perfil")
            actividades = r.optJSONObject("actividades")?.keys()?.asSequence()?.toList() ?: actividades
            fun s(k: String) = if (p.isNull(k)) "" else p.optString(k)
            peso = s("peso_kg"); altura = s("altura_cm"); edad = s("edad"); sexo = s("sexo")
            dormir = s("dormir"); despertar = s("despertar"); usarFinde = p.optBoolean("usar_finde")
            dormirFinde = s("dormir_finde"); despertarFinde = s("despertar_finde")
            detectorPersonal = p.optBoolean("detector_horario_personal", true)
            habituales.clear()
            val h = p.optJSONArray("ejercicio_habitual") ?: JSONArray()
            for (i in 0 until h.length()) {
                val e = h.getJSONObject(i)
                val d = e.optJSONArray("dias") ?: JSONArray()
                habituales += EjercicioHabitual((0 until d.length()).map { d.getString(it) }.toSet(),
                    e.optString("hora", "18:00"), e.optString("minutos", "30").removeSuffix(".0"),
                    e.optString("actividad", "ejercicio (sin especificar)"))
            }
            cargado = true
            estado = "✅ Conectado por ${if (Api.activo(ctx) == "afuera") "Tailscale (afuera)" else "wifi de casa"}" +
                    " · pasos hoy: ${r.optInt("pasos_hoy")}"
        } catch (e: Exception) { estado = "❌ ${e.message}" }
    }
    LaunchedEffect(Unit) { cargar() }

    val permisos = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { res ->
        if (res[Manifest.permission.ACTIVITY_RECOGNITION] == true) {
            ServicioPasos.marcarActivo(ctx, true); ServicioPasos.actualizar(ctx); pasosActivo = true
        } else Toast.makeText(ctx, "Sin permiso de actividad física no se pueden contar pasos", Toast.LENGTH_LONG).show()
    }

    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp)) {
        Tarjeta("👁️ Lectura") {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Tema claro (fondo blanco, alto contraste)", color = TEXTO, modifier = Modifier.weight(1f))
                Switch(checked = Tema.claro.value, onCheckedChange = { Tema.guardar(ctx, it) })
            }
            Text("Tamaño del texto y de los gráficos", color = TEXTO)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
                listOf(1.0f to "100%", 1.15f to "115%", 1.3f to "130%", 1.5f to "150%").forEach { (v, n) ->
                    FilterChip(selected = kotlin.math.abs(Lectura.escala.floatValue - v) < 0.01f,
                        onClick = { Lectura.guardar(ctx, v) }, label = { Text(n) })
                }
            }
        }
        Tarjeta("Servidor (tu PC)") {
            Text("La ventana \"4 Servidor celular\" de iniciar_todo.bat muestra la dirección de casa (http://192.168.x.x:8766). " +
                    "Para usarla afuera, poné también la de Tailscale (http://100.x.x.x:8766): la app prueba una y si no responde, la otra.",
                color = MUDO, fontSize = 13.sp)
            OutlinedTextField(url, { url = it }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("En casa (wifi)") })
            OutlinedTextField(urlRemota, { urlRemota = it }, Modifier.fillMaxWidth(), singleLine = true,
                label = { Text("Fuera de casa (Tailscale)") }, placeholder = { Text("http://100.x.x.x:8766") })
            Button(onClick = {
                Api.guardarServidor(ctx, url); Api.guardarServidorRemoto(ctx, urlRemota); estado = "Probando…"
                alcance.launch { cargar() }
            }, modifier = Modifier.padding(top = 6.dp)) { Text("Guardar y probar") }
            if (estado.isNotEmpty()) Text(estado, color = TEXTO, modifier = Modifier.padding(top = 6.dp))
        }

        Tarjeta("⚖️ Balanza") {
            var estadoBal by remember { mutableStateOf("") }
            var midiendo by remember { mutableStateOf(false) }
            var ultimas by remember { mutableStateOf<JSONArray?>(null) }
            var historial by remember { mutableStateOf<JSONObject?>(null) }
            suspend fun cargarBalanza() {
                try {
                    val r = Api.balanzaResumen(ctx)
                    ultimas = r.optJSONArray("mediciones"); historial = r.optJSONObject("historial")
                } catch (_: Exception) { }
            }
            LaunchedEffect(Unit) { cargarBalanza() }
            fun pesar() {
                midiendo = true
                alcance.launch {
                    val sexoN = if (sexo == "mujer") 2 else 1
                    val edadN = edad.toDoubleOrNull()?.toInt() ?: 50
                    val alturaN = altura.toDoubleOrNull()?.toInt() ?: 170
                    estadoBal = try { Balanza.medir(ctx, sexoN, edadN, alturaN) { estadoBal = it } }
                                catch (e: Exception) { "❌ ${e.message}" }
                    midiendo = false
                    cargarBalanza()
                }
            }
            val permisosBt = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { res ->
                if (res.values.all { it }) pesar()
                else Toast.makeText(ctx, "Sin permiso de Bluetooth no se puede leer la balanza", Toast.LENGTH_LONG).show()
            }
            Text("Tocá \"Pesarme\" y subite descalzo. La app lee peso e impedancia de la balanza SWAN y los manda a la PC " +
                    "(balanza.csv). Medite siempre igual: a la mañana, en ayunas y con los pies secos.", color = MUDO, fontSize = 13.sp)
            Button(enabled = !midiendo, modifier = Modifier.fillMaxWidth().padding(top = 6.dp).height(52.dp), onClick = {
                val req = if (Build.VERSION.SDK_INT >= 31) arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
                          else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
                if (req.all { androidx.core.content.ContextCompat.checkSelfPermission(ctx, it) == PackageManager.PERMISSION_GRANTED }) pesar()
                else permisosBt.launch(req)
            }) { Text(if (midiendo) "Midiendo…" else "Pesarme", fontWeight = FontWeight.SemiBold) }
            if (estadoBal.isNotEmpty()) Text(estadoBal, color = TEXTO, modifier = Modifier.padding(top = 6.dp))
            ultimas?.let { lista -> if (lista.length() > 0) TablaBalanza(lista) }
            historial?.let { HistorialPeso(it) }
        }

        Tarjeta("👣 Pasos") {
            if (!ServicioPasos.hayContador(ctx)) Text("Este celular no tiene contador de pasos.", color = NARANJA)
            else Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Contar pasos con el celular", color = TEXTO, modifier = Modifier.weight(1f))
                Switch(checked = pasosActivo, onCheckedChange = { on ->
                    if (on) {
                        val falta = mutableListOf<String>()
                        if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACTIVITY_RECOGNITION) != PackageManager.PERMISSION_GRANTED)
                            falta += Manifest.permission.ACTIVITY_RECOGNITION
                        if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
                            falta += Manifest.permission.POST_NOTIFICATIONS
                        if (falta.isEmpty()) { ServicioPasos.marcarActivo(ctx, true); ServicioPasos.actualizar(ctx); pasosActivo = true }
                        else permisos.launch(falta.toTypedArray())
                    } else { ServicioPasos.marcarActivo(ctx, false); ServicioPasos.actualizar(ctx); pasosActivo = false }
                })
            }
            Text("Usa el contador de hardware del celular (casi no gasta batería). Los pasos se mandan a la PC cada 5 min; " +
                    "si no hay conexión, se guardan y se mandan después.", color = MUDO, fontSize = 12.sp)
        }

        TarjetaAlertas()
        TarjetaNfc()

        if (cargado) {
            Tarjeta("😴 Horario de sueño") {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    CampoHora("Me duermo", dormir, Modifier.weight(1f)) { dormir = it }
                    CampoHora("Me despierto", despertar, Modifier.weight(1f)) { despertar = it }
                }
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 6.dp)) {
                    Text("Otro horario sáb. y dom.", color = TEXTO, modifier = Modifier.weight(1f))
                    Switch(checked = usarFinde, onCheckedChange = { usarFinde = it })
                }
                if (usarFinde) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    CampoHora("Me duermo", dormirFinde, Modifier.weight(1f)) { dormirFinde = it }
                    CampoHora("Me despierto", despertarFinde, Modifier.weight(1f)) { despertarFinde = it }
                }
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 6.dp)) {
                    Text("Buscar ingestas solo mientras estoy despierto (si no, horario de la tesis 08:00–21:30)",
                        color = TEXTO, fontSize = 13.sp, modifier = Modifier.weight(1f))
                    Switch(checked = detectorPersonal, onCheckedChange = { detectorPersonal = it })
                }
            }

            Tarjeta("🧍 Perfil (para calcular calorías del ejercicio)") {
                val num = KeyboardOptions(keyboardType = KeyboardType.Decimal)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(peso, { peso = it }, Modifier.weight(1f), label = { Text("Peso kg") }, keyboardOptions = num, singleLine = true)
                    OutlinedTextField(altura, { altura = it }, Modifier.weight(1f), label = { Text("Altura cm") }, keyboardOptions = num, singleLine = true)
                    OutlinedTextField(edad, { edad = it }, Modifier.weight(1f), label = { Text("Edad") }, keyboardOptions = num, singleLine = true)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
                    FilterChip(selected = sexo == "hombre", onClick = { sexo = "hombre" }, label = { Text("Hombre") })
                    FilterChip(selected = sexo == "mujer", onClick = { sexo = "mujer" }, label = { Text("Mujer") })
                }
                Text("kcal = MET corregido × peso × horas (Compendio de Actividades Físicas 2024). " +
                        "La corrección usa tu metabolismo en reposo estimado con peso, altura, edad y sexo.",
                    color = MUDO, fontSize = 12.sp)
            }

            Tarjeta("🏃 Ejercicio habitual") {
                Text("Si no sabés qué vas a hacer, dejá \"ejercicio (sin especificar)\".", color = MUDO, fontSize = 12.sp)
                habituales.forEachIndexed { i, e ->
                    Column(Modifier.padding(vertical = 6.dp)) {
                        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                            DIAS.forEach { d ->
                                FilterChip(selected = d in e.dias, onClick = {
                                    e.dias = if (d in e.dias) e.dias - d else e.dias + d
                                }, label = { Text(d.take(2), fontSize = 11.sp) })
                            }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            CampoHora("Hora", e.hora, Modifier.weight(1f)) { e.hora = it }
                            OutlinedTextField(e.minutos, { e.minutos = it }, Modifier.weight(1f), label = { Text("Minutos") },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), singleLine = true)
                            TextButton(onClick = { habituales.removeAt(i) }) { Text("Quitar") }
                        }
                        SelectorActividad(e.actividad, actividades) { e.actividad = it }
                    }
                }
                OutlinedButton(onClick = {
                    habituales += EjercicioHabitual(setOf("lun", "mie", "vie"), "18:00", "45", "ejercicio (sin especificar)")
                }) { Text("+ Agregar horario") }
            }

            Button(modifier = Modifier.fillMaxWidth().padding(12.dp).height(52.dp),
                colors = ButtonDefaults.buttonColors(containerColor = VERDE), onClick = {
                    val p = JSONObject()
                        .put("peso_kg", peso.replace(",", ".").toDoubleOrNull() ?: JSONObject.NULL)
                        .put("altura_cm", altura.replace(",", ".").toDoubleOrNull() ?: JSONObject.NULL)
                        .put("edad", edad.toIntOrNull() ?: JSONObject.NULL).put("sexo", sexo)
                        .put("dormir", dormir).put("despertar", despertar).put("usar_finde", usarFinde)
                        .put("dormir_finde", dormirFinde).put("despertar_finde", despertarFinde)
                        .put("detector_horario_personal", detectorPersonal)
                        .put("ejercicio_habitual", JSONArray(habituales.map { it.json() }))
                    alcance.launch {
                        try { Api.guardarPerfil(ctx, p); Toast.makeText(ctx, "Perfil guardado en la PC", Toast.LENGTH_SHORT).show() }
                        catch (e: Exception) { Toast.makeText(ctx, "Error: ${e.message}", Toast.LENGTH_LONG).show() }
                    }
                }) { Text("Guardar perfil y horarios", color = androidx.compose.ui.graphics.Color.White, fontWeight = FontWeight.SemiBold) }

            Tarjeta("⏱️ Registrar un ejercicio") {
                SelectorActividad(actAhora, actividades) { actAhora = it }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(minAhora, { minAhora = it }, Modifier.weight(1f), label = { Text("Minutos") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), singleLine = true)
                    Column(Modifier.weight(2f)) {
                        Text("Empezó hace", color = MUDO, fontSize = 12.sp)
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                            listOf(0, 30, 60, 120).forEach { m ->
                                FilterChip(selected = haceMin == m, onClick = { haceMin = m },
                                    label = { Text(if (m == 0) "ahora" else "${m}′", fontSize = 11.sp) })
                            }
                        }
                    }
                }
                Spacer(Modifier.height(6.dp))
                Button(onClick = {
                    val e = JSONObject().put("actividad", actAhora).put("minutos", minAhora.toDoubleOrNull() ?: 30.0)
                        .put("inicio_utc", Instant.ofEpochMilli(System.currentTimeMillis() - haceMin * 60_000L).toString())
                    alcance.launch {
                        try {
                            val r = Api.ejercicio(ctx, e)
                            Toast.makeText(ctx, "Registrado: ${r.optDouble("kcal").toInt()} kcal", Toast.LENGTH_LONG).show()
                        } catch (ex: Exception) { Toast.makeText(ctx, "Error: ${ex.message}", Toast.LENGTH_LONG).show() }
                    }
                }) { Text("Registrar") }
            }
        }

        Tarjeta("Importante") {
            Text("Las predicciones son una orientación para anticiparte y aprender. No las uses para decidir dosis de " +
                    "insulina ni otros tratamientos.", color = MUDO, fontSize = 13.sp)
        }
    }
}


@Composable
fun TarjetaAlertas() {
    val ctx = LocalContext.current
    var c by remember { mutableStateOf(Alertas.config(ctx)) }
    fun poner(n: Alertas.Config) {
        val cambiaServicio = n.activa != c.activa
        c = n; Alertas.guardar(ctx, n)
        if (cambiaServicio) ServicioPasos.actualizar(ctx)
    }
    val permisos = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { r ->
        if (r.values.all { it }) poner(c.copy(activa = true))
        else Toast.makeText(ctx, "Hacen falta los permisos de notificaciones y actividad física", Toast.LENGTH_LONG).show()
    }
    @Composable
    fun Ajuste(nombre: String, valor: Int, paso: Int, rango: IntRange, alCambiar: (Int) -> Unit) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 4.dp)) {
            Text(nombre, color = TEXTO, modifier = Modifier.weight(1f))
            OutlinedButton(onClick = { alCambiar((valor - paso).coerceIn(rango)) }) { Text("−") }
            Text("$valor", color = TEXTO, fontWeight = FontWeight.Bold, fontSize = 18.sp,
                modifier = Modifier.padding(horizontal = 10.dp))
            OutlinedButton(onClick = { alCambiar((valor + paso).coerceIn(rango)) }) { Text("+") }
        }
    }
    Tarjeta("⌚ Alertas al celular y al reloj") {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Avisarme si me paso de un umbral", color = TEXTO, modifier = Modifier.weight(1f))
            Switch(checked = c.activa, onCheckedChange = { on ->
                if (!on) { poner(c.copy(activa = false)); return@Switch }
                val falta = mutableListOf<String>()
                if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
                    falta += Manifest.permission.POST_NOTIFICATIONS
                if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACTIVITY_RECOGNITION) != PackageManager.PERMISSION_GRANTED)
                    falta += Manifest.permission.ACTIVITY_RECOGNITION
                if (falta.isEmpty()) poner(c.copy(activa = true)) else permisos.launch(falta.toTypedArray())
            })
        }
        if (c.activa) {
            Ajuste("Glucosa baja (mg/dL)", c.bajo, 5, 55..100) { poner(c.copy(bajo = it)) }
            Ajuste("Glucosa alta (mg/dL)", c.alto, 10, 150..350) { poner(c.copy(alto = it)) }
            Ajuste("Repetir cada (min)", c.repetirMin, 5, 5..60) { poner(c.copy(repetirMin = it)) }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Avisar si el pronóstico a 30′ baja del umbral", color = TEXTO, modifier = Modifier.weight(1f))
                Switch(checked = c.pronostico, onCheckedChange = { poner(c.copy(pronostico = it)) })
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Avisar si faltan datos 20 min", color = TEXTO, modifier = Modifier.weight(1f))
                Switch(checked = c.sinDatos, onCheckedChange = { poner(c.copy(sinDatos = it)) })
            }
            OutlinedButton(onClick = {
                Alertas.notificar(ctx, 199, "Prueba de alerta", "Si ves esto en el reloj, las alertas de glucosa van a llegar.")
            }, modifier = Modifier.padding(top = 6.dp)) { Text("Enviar alerta de prueba") }
        }
        Text("Se revisan cada minuto. La baja se repite cada 10 min mientras siga. Para que lleguen al reloj, " +
                "en la app del reloj (Huawei Health → tu reloj → Notificaciones) activá \"Glucosa S(t)\". " +
                "Son un complemento: no reemplazan las alarmas de la app de Libre.", color = MUDO, fontSize = 12.sp)
    }
}


/** Última medición de la balanza con los parámetros que calcula la PC, y la diferencia con la anterior. */
@Composable
private fun TablaBalanza(lista: JSONArray) {
    val u = lista.getJSONObject(0)
    val prev = if (lista.length() > 1) lista.getJSONObject(1) else null
    @Composable fun fila(nombre: String, clave: String, unidad: String, menosEsMejor: Boolean? = null) {
        if (!u.has(clave) || u.isNull(clave)) return
        val v = u.optDouble(clave)
        val txtV = if (v % 1.0 == 0.0) v.toInt().toString() else "%.1f".format(v)
        var dif = ""
        var colorDif = MUDO
        if (prev != null && prev.has(clave) && !prev.isNull(clave)) {
            val d = v - prev.optDouble(clave)
            if (kotlin.math.abs(d) >= 0.05) {
                dif = (if (d > 0) "+" else "") + "%.1f".format(d)
                if (menosEsMejor != null) colorDif = if ((d < 0) == menosEsMejor) VERDE else ROJO
            }
        }
        Row(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
            Text(nombre, color = TEXTO, fontSize = 15.sp, modifier = Modifier.weight(1f))
            Text("$txtV $unidad", color = TEXTO, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            Text(dif, color = colorDif, fontSize = 13.sp, modifier = Modifier.width(56.dp).padding(start = 8.dp))
        }
    }
    Column(Modifier.padding(top = 10.dp)) {
        Text("Última medición: ${u.optString("fecha")}" + (prev?.let { "  (cambio vs ${it.optString("fecha")})" } ?: ""),
            color = MUDO, fontSize = 13.sp)
        fila("Peso", "peso_kg", "kg", true)
        fila("IMC", "imc", "", true)
        fila("Impedancia", "impedancia_ohm", "Ω")
        fila("Grasa", "grasa_pct", "%", true)
        fila("Grasa", "grasa_kg", "kg", true)
        fila("Masa libre de grasa", "masa_libre_grasa_kg", "kg", false)
        fila("Músculo esquelético", "musculo_kg", "kg", false)
        fila("Índice muscular", "musculo_indice", "kg/m²", false)
        fila("Agua corporal", "agua_l", "L")
        fila("Agua", "agua_pct", "%")
        Text("Calculado en la PC con ecuaciones de bioimpedancia (Sun 2003, Janssen 2000). Según la balanza: " +
                listOfNotNull(u.optDouble("grasa_pct_balanza").takeIf { !it.isNaN() }?.let { "grasa $it %" },
                    u.optDouble("musculo_pct_balanza").takeIf { !it.isNaN() }?.let { "músculo $it %" },
                    u.optDouble("agua_pct_balanza").takeIf { !it.isNaN() }?.let { "agua $it %" }).joinToString(", ") +
                ". Mirá la tendencia más que el número exacto.", color = MUDO, fontSize = 12.sp,
            modifier = Modifier.padding(top = 6.dp))
    }
}


/** Un peso por dia (solo los bien tomados: a la manana, descalzo, sin atipicas), la tendencia y la grasa estimada. */
@Composable
private fun HistorialPeso(h: JSONObject) {
    val dias = h.optJSONArray("dias") ?: return
    if (dias.length() == 0) return
    val fmt = java.time.format.DateTimeFormatter.ofPattern("dd/MM")
    fun t(f: String) = java.time.LocalDate.parse(f).atTime(7, 0).atZone(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli()
    val pesos = (0 until dias.length()).map { dias.getJSONObject(it) }
    Column(Modifier.padding(top = 14.dp)) {
        Text("Historial de pesos bien tomados", color = TEXTO, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
        Text("Uno por día: ${h.optString("criterio")}", color = MUDO, fontSize = 12.sp)
        val pend = h.optDouble("pendiente_kg_semana")
        if (!pend.isNaN()) Text("Ritmo de los últimos 14 días: " + (if (pend > 0) "+" else "") + "%.2f kg/semana".format(pend),
            color = if (pend <= 0) VERDE else NARANJA, fontSize = 14.sp, fontWeight = FontWeight.SemiBold,
            modifier = Modifier.padding(top = 4.dp))
        if (pesos.size >= 2) {
            Grafico(listOf(
                Serie(pesos.map { Punto(t(it.optString("fecha")), it.optDouble("peso_kg")) }, AZUL, 1.5f, conPuntos = true),
                Serie(pesos.map { Punto(t(it.optString("fecha")), it.optDouble("tendencia_kg")) }, VERDE, 3f)),
                etiquetaX = { java.time.Instant.ofEpochMilli(it).atZone(java.time.ZoneId.systemDefault()).format(fmt) },
                lineasH = listOf(69.0 to VERDE.copy(alpha = 0.4f)), alto = 170.dp,
                modifier = Modifier.padding(top = 6.dp))
            Leyenda(listOf(AZUL to "peso del día", VERDE to "tendencia", VERDE.copy(alpha = 0.4f) to "meta 69 kg"))
        }
        Row(Modifier.fillMaxWidth().padding(top = 6.dp)) {
            listOf("Día", "Peso", "Tendencia", "Grasa kg*", "Imp. Ω").forEach {
                Text(it, color = MUDO, fontSize = 12.sp, modifier = Modifier.weight(1f))
            }
        }
        pesos.reversed().take(14).forEach { d ->
            Row(Modifier.fillMaxWidth().padding(vertical = 2.dp)) {
                Text(java.time.LocalDate.parse(d.optString("fecha")).format(fmt), color = TEXTO, fontSize = 14.sp, modifier = Modifier.weight(1f))
                Text("%.1f".format(d.optDouble("peso_kg")), color = TEXTO, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                Text("%.1f".format(d.optDouble("tendencia_kg")), color = VERDE, fontSize = 14.sp, modifier = Modifier.weight(1f))
                Text(d.optDouble("grasa_kg").let { if (it.isNaN()) "–" else "%.1f".format(it) }, color = TEXTO, fontSize = 14.sp, modifier = Modifier.weight(1f))
                Text(d.optDouble("impedancia_ohm").let { if (it.isNaN()) "–" else "%.0f".format(it) }, color = MUDO, fontSize = 14.sp, modifier = Modifier.weight(1f))
            }
        }
        Text("* Grasa estimada en la PC con la impedancia (Sun 2003), la misma fórmula todos los días para que sea comparable. " +
                "Las mediciones descartadas (sin impedancia, fuera de la mañana o atípicas) no entran.",
            color = MUDO, fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp))
    }
}
