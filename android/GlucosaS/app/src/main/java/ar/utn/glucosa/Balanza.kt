package ar.utn.glucosa

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.LocalDateTime
import java.util.UUID
import kotlin.coroutines.resume

/**
 * Balanza de bioimpedancia "SWAN" (protocolo Icomon/MGB, el mismo del MGBHandler de openScale).
 * Servicio 0xFFB0: comandos por 0xFFB1 (sin respuesta), mediciones por notificaciones de 0xFFB2.
 *   paquete de 8 bytes tipo 0xCA -> peso final (decimas de kg)
 *   paquete de 8 bytes tipo 0xCB -> impedancia (ohmios)
 *   paquetes de 20 bytes          -> composicion calculada por la balanza (si la manda)
 * La medicion se manda a la PC (POST /api/balanza). Si la PC no responde, queda guardada y se reenvia.
 */
object Balanza {
    private val SERVICIO = UUID.fromString("0000ffb0-0000-1000-8000-00805f9b34fb")
    private val CFG = UUID.fromString("0000ffb1-0000-1000-8000-00805f9b34fb")
    private val DATOS = UUID.fromString("0000ffb2-0000-1000-8000-00805f9b34fb")
    private val CCCD = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
    private const val NOMBRE = "SWAN"
    private const val PENDIENTES = "balanza_pendientes"

    class Medicion {
        var peso: Double? = null
        var imp: Int? = null
        val comp = JSONObject()
        val crudo = JSONArray()                     // paquetes recibidos (hex), para depurar la composicion
        fun completa() = peso != null && imp != null
        fun conComposicion() = comp.has("grasa") && comp.has("musculo")
    }

    private fun u(b: Byte) = b.toInt() and 0xFF

    /** Trama AC 02 b2 b3 b4 b5 CC chk; chk = byte bajo de la suma de b2..CC. */
    fun comando(b2: Int, b3: Int, b4: Int, b5: Int): ByteArray {
        val c = intArrayOf(b2 and 0xFF, b3 and 0xFF, b4 and 0xFF, b5 and 0xFF, 0xCC)
        return byteArrayOf(0xAC.toByte(), 0x02) + ByteArray(c.size) { c[it].toByte() } + byteArrayOf((c.sum() and 0xFF).toByte())
    }

    fun interpretar(d: ByteArray, m: Medicion) {
        if (d.size == 8 && u(d[0]) == 0xAC && u(d[1]) == 0x02) {
            when (u(d[6])) {
                0xCA -> if (u(d[4]) == 0 && u(d[5]) == 0) m.peso = ((u(d[2]) shl 8) or u(d[3])) / 10.0
                0xCB -> if (u(d[2]) == 0xFD && u(d[3]) == 0x01) {
                    val z = (u(d[4]) shl 8) or u(d[5])
                    if (z in 1..1499) m.imp = z
                }
            }
        } else if (d.size == 20 && u(d[0]) == 0xAC && (u(d[1]) == 2 || u(d[1]) == 3) && u(d[2]) == 0xFF) {
            m.comp.put("peso", ((u(d[12]) shl 8) or u(d[13])) / 10.0)
            m.comp.put("grasa", ((u(d[16]) shl 8) or u(d[17])) / 10.0)
        } else if (d.size == 20 && u(d[0]) == 0x01 && u(d[1]) == 0x00) {
            fun le(i: Int) = (u(d[i]) or (u(d[i + 1]) shl 8)) / 10.0
            m.comp.put("musculo", le(2)); m.comp.put("hueso", le(6)); m.comp.put("agua", le(8))
        }
    }

    @SuppressLint("MissingPermission")
    private suspend fun buscar(ctx: Context): BluetoothDevice? = withTimeoutOrNull(60_000) {
        suspendCancellableCoroutine<BluetoothDevice?> { cont ->
            val adapter = (ctx.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager).adapter
            val scanner = adapter?.bluetoothLeScanner
            if (scanner == null) { cont.resume(null); return@suspendCancellableCoroutine }
            val cb = object : ScanCallback() {
                override fun onScanResult(tipo: Int, r: ScanResult) {
                    try { scanner.stopScan(this) } catch (_: Exception) { }
                    if (cont.isActive) cont.resume(r.device)
                }
                override fun onScanFailed(error: Int) { if (cont.isActive) cont.resume(null) }
            }
            scanner.startScan(listOf(ScanFilter.Builder().setDeviceName(NOMBRE).build()),
                ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), cb)
            cont.invokeOnCancellation { try { scanner.stopScan(cb) } catch (_: Exception) { } }
        }
    }

    @SuppressLint("MissingPermission")
    private suspend fun leer(ctx: Context, dev: BluetoothDevice, sexo: Int, edad: Int, altura: Int,
                             estado: (String) -> Unit): Medicion {
        val m = Medicion()
        val fin = CompletableDeferred<Unit>()
        val ahora = LocalDateTime.now()
        val comandos = listOf(comando(0xF7, 0, 0, 0), comando(0xFA, 0, 0, 0), comando(0xFB, sexo, edad, altura),
            comando(0xFD, ahora.year - 2000, ahora.monthValue, ahora.dayOfMonth),
            comando(0xFC, ahora.hour, ahora.minute, ahora.second), comando(0xFE, 0x06, 1, 0))

        fun recibir(v: ByteArray) {
            if (m.crudo.length() < 60) m.crudo.put(v.joinToString("") { "%02x".format(it) })
            interpretar(v, m)
            m.peso?.let { estado("Peso $it kg · midiendo impedancia (quedate quieto, descalzo)…") }
            if (m.completa()) fin.complete(Unit)
        }

        val cb = object : BluetoothGattCallback() {
            override fun onConnectionStateChange(g: BluetoothGatt, status: Int, nuevo: Int) {
                if (nuevo == BluetoothProfile.STATE_CONNECTED) g.discoverServices()
                else if (nuevo == BluetoothProfile.STATE_DISCONNECTED) fin.complete(Unit)
            }

            override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
                val ch = g.getService(SERVICIO)?.getCharacteristic(DATOS)
                val desc = ch?.getDescriptor(CCCD)
                if (ch == null || desc == null) { fin.complete(Unit); return }
                g.setCharacteristicNotification(ch, true)
                if (Build.VERSION.SDK_INT >= 33) g.writeDescriptor(desc, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE)
                else {
                    @Suppress("DEPRECATION")
                    desc.value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
                    @Suppress("DEPRECATION")
                    g.writeDescriptor(desc)
                }
            }

            override fun onDescriptorWrite(g: BluetoothGatt, d: BluetoothGattDescriptor, status: Int) {
                // notificaciones activas: mandar los comandos de inicio, uno cada 200 ms
                CoroutineScope(Dispatchers.IO).launch {
                    val cfg = g.getService(SERVICIO)?.getCharacteristic(CFG) ?: return@launch
                    for (c in comandos) {
                        if (Build.VERSION.SDK_INT >= 33) g.writeCharacteristic(cfg, c, BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE)
                        else {
                            cfg.writeType = BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
                            @Suppress("DEPRECATION")
                            cfg.value = c
                            @Suppress("DEPRECATION")
                            g.writeCharacteristic(cfg)
                        }
                        delay(200)
                    }
                    estado("Balanza lista: subite (o quedate arriba) descalzo…")
                }
            }

            override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray) {
                recibir(value)
            }

            @Deprecated("Android 12 o anterior")
            override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
                @Suppress("DEPRECATION")
                c.value?.let { recibir(it) }
            }
        }

        val gatt = dev.connectGatt(ctx, false, cb, BluetoothDevice.TRANSPORT_LE)
        try {
            withTimeoutOrNull(70_000) { fin.await() }
            // la balanza calcula la composicion despues de la impedancia: esperar hasta 10 s a que llegue
            if (m.completa()) {
                estado("Peso ${m.peso} kg · impedancia ${m.imp} Ω · esperando la composición (no te bajes)…")
                withTimeoutOrNull(10_000) { while (!m.conComposicion()) delay(200) }
                delay(500)
            } else delay(1500)
        } finally {
            try { gatt.disconnect(); gatt.close() } catch (_: Exception) { }
        }
        return m
    }

    /** Busca la balanza, mide y manda el resultado a la PC. Devuelve un texto para mostrar. */
    suspend fun medir(ctx: Context, sexo: Int, edad: Int, altura: Int, estado: (String) -> Unit): String {
        estado("Buscando la balanza… subite descalzo para encenderla")
        val dev = buscar(ctx) ?: return "No encontré la balanza. ¿Está encendida y el Bluetooth del celular activo?"
        estado("Conectando…")
        val m = leer(ctx, dev, sexo, edad, altura, estado)
        val peso = m.peso ?: m.comp.optDouble("peso").takeIf { !it.isNaN() }
            ?: return "Se conectó pero no llegó la medición. Probá de nuevo."
        val j = JSONObject().put("utc", Instant.now().toString()).put("peso_kg", peso)
        m.imp?.let { j.put("impedancia_ohm", it) }
        if (m.comp.length() > 0) j.put("composicion_balanza", m.comp)
        if (m.crudo.length() > 0) j.put("paquetes", m.crudo)
        val envio = enviar(ctx, j)
        return "Peso $peso kg" + (m.imp?.let { " · impedancia $it Ω" } ?: " · sin impedancia") +
                (if (m.conComposicion()) " · grasa ${m.comp.optDouble("grasa")} %" else " · la balanza no mandó la composición") +
                "\n$envio"
    }

    /** Agrega la medicion a la cola y manda todo lo pendiente; si la PC no responde, queda para despues. */
    suspend fun enviar(ctx: Context, nueva: JSONObject? = null): String {
        val prefs = ctx.getSharedPreferences("glucosa", Context.MODE_PRIVATE)
        val cola = JSONArray(prefs.getString(PENDIENTES, "[]"))
        if (nueva != null) cola.put(nueva)
        if (cola.length() == 0) return ""
        prefs.edit().putString(PENDIENTES, cola.toString()).apply()
        return try {
            Api.balanza(ctx, JSONObject().put("mediciones", cola))
            prefs.edit().putString(PENDIENTES, "[]").apply()
            "✅ Enviada a la PC"
        } catch (e: Exception) {
            "⏳ Guardada en el celular; se envía cuando la PC responda (${cola.length()} pendiente/s)"
        }
    }
}
