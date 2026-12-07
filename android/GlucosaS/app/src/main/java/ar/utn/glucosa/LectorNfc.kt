package ar.utn.glucosa

import android.app.Activity
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.nfc.tech.NfcV
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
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
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/**
 * Lectura NFC del sensor Libre SOLO con comandos de lectura ISO 15693:
 *  - 0xA1 (propio de Abbott, fabricante 0x07): patchInfo, identifica la variante.
 *  - 0x20 (Read Single Block) bloques 0..42: FRAM de 344 bytes.
 * No se envía ningún comando de escritura, activación ni calibración.
 */
object LectorNfc {
    private fun hex(b: ByteArray) = b.joinToString("") { "%02x".format(it) }

    private fun pedir(v: NfcV, cmd: ByteArray, intentos: Int = 3): ByteArray? {
        repeat(intentos) {
            try {
                val r = v.transceive(cmd)
                if (r.isNotEmpty() && r[0].toInt() == 0) return r.copyOfRange(1, r.size)
            } catch (_: Exception) { Thread.sleep(40) }
        }
        return null
    }

    fun leer(tag: Tag): JSONObject {
        val o = JSONObject()
        val errores = JSONArray()
        o.put("uid", hex(tag.id))
        o.put("hora_celular_utc", java.time.Instant.now().toString())
        val v = NfcV.get(tag) ?: return o.put("errores", errores.put("no es ISO 15693 (NfcV)"))
        try {
            v.connect()
            val patch = pedir(v, byteArrayOf(0x02, 0xA1.toByte(), 0x07))
            if (patch != null) o.put("patch_info", hex(patch)) else errores.put("patchInfo (0xA1) rechazado")
            val fram = java.io.ByteArrayOutputStream()
            var fallas = 0
            for (b in 0 until 43) {
                val r = pedir(v, byteArrayOf(0x02, 0x20, b.toByte()))
                if (r != null && r.size >= 8) fram.write(r, 0, 8)
                else { errores.put("bloque $b no se pudo leer"); fram.write(ByteArray(8)); fallas++ }
                if (fallas >= 3 && fram.size() <= 24) break   // el sensor no deja leer: no insistir
            }
            o.put("fram", hex(fram.toByteArray()))
        } catch (e: Exception) {
            errores.put("conexión: ${e.message}")
        } finally {
            try { v.close() } catch (_: Exception) {}
        }
        return o.put("errores", errores)
    }
}

@Composable
fun TarjetaNfc() {
    val ctx = LocalContext.current
    val alcance = rememberCoroutineScope()
    val adaptador = remember { NfcAdapter.getDefaultAdapter(ctx) }
    var esperando by remember { mutableStateOf(false) }
    var estado by remember { mutableStateOf("") }

    DisposableEffect(esperando) {
        val act = ctx as? Activity
        if (esperando && act != null && adaptador != null) {
            adaptador.enableReaderMode(act, { tag ->
                val datos = LectorNfc.leer(tag)
                act.runOnUiThread {
                    esperando = false
                    estado = "Leído. Enviando a la PC…"
                    alcance.launch {
                        estado = try {
                            val r = Api.nfc(ctx, datos)
                            buildString {
                                append("Variante: ${r.optString("variante")}\n")
                                append("patchInfo: ${r.optString("patch_info")}\n")
                                append("Descifrado: ${r.optString("descifrado")}\n")
                                if (r.has("temp_cruda")) append("Temperatura cruda: ${r.optInt("temp_cruda")} (valor del termistor, no °C)\n")
                                if (r.has("min_sensor")) append("Minutos del sensor: ${r.optInt("min_sensor")}\n")
                                val e = r.optJSONArray("errores")
                                if (e != null && e.length() > 0) append("Avisos: ${e.length()} (detalle en la PC)")
                            }
                        } catch (e: Exception) { "No se pudo enviar a la PC: ${e.message}" }
                    }
                }
            }, NfcAdapter.FLAG_READER_NFC_V or NfcAdapter.FLAG_READER_SKIP_NDEF_CHECK, null)
        }
        onDispose { if (act != null && adaptador != null) try { adaptador.disableReaderMode(act) } catch (_: Exception) {} }
    }

    Tarjeta("📡 Sensor por NFC (experimental)") {
        Column {
            Text("Lee la memoria del sensor solo con comandos de lectura para ver la variante y, si se puede, la temperatura cruda. No reemplaza al escaneo de la app oficial.",
                color = MUDO, fontSize = 14.sp)
            when {
                adaptador == null -> Text("Este celular no tiene NFC.", color = ROJO)
                !adaptador.isEnabled -> Text("Activá NFC en los ajustes del celular.", color = NARANJA)
                else -> Button(
                    onClick = { esperando = !esperando; if (esperando) estado = "Apoyá el celular sobre el sensor y quedate quieto 2 segundos…" },
                    colors = ButtonDefaults.buttonColors(containerColor = if (esperando) NARANJA else AZUL),
                    modifier = Modifier.fillMaxWidth().padding(top = 8.dp)
                ) { Text(if (esperando) "Cancelar" else "Leer sensor (NFC)", fontWeight = FontWeight.Bold) }
            }
            if (estado.isNotEmpty()) Text(estado, color = TEXTO, modifier = Modifier.padding(top = 8.dp))
        }
    }
}
