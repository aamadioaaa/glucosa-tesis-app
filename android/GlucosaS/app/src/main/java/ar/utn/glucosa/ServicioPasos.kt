package ar.utn.glucosa

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Build
import android.os.IBinder
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant

/**
 * Cuenta pasos con el sensor TYPE_STEP_COUNTER del celular (contador acumulado de hardware,
 * casi sin consumo de bateria), los agrupa por minuto y los manda a la PC cada 5 minutos.
 * Si la PC no responde, los guarda y los reintenta despues.
 */
class ServicioPasos : Service(), SensorEventListener {
    private val alcance = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private lateinit var sm: SensorManager

    companion object {
        private const val CANAL = "pasos"
        private const val PREFS = "pasos"

        fun iniciar(ctx: Context) {
            ctx.startForegroundService(Intent(ctx, ServicioPasos::class.java))
        }

        fun detener(ctx: Context) {
            ctx.stopService(Intent(ctx, ServicioPasos::class.java))
        }

        fun activo(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean("activo", false)
        fun marcarActivo(ctx: Context, v: Boolean) =
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean("activo", v).apply()

        fun hayContador(ctx: Context): Boolean =
            (ctx.getSystemService(Context.SENSOR_SERVICE) as SensorManager).getDefaultSensor(Sensor.TYPE_STEP_COUNTER) != null
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CANAL, "Conteo de pasos", NotificationManager.IMPORTANCE_LOW))
        val noti = Notification.Builder(this, CANAL)
            .setContentTitle("Glucosa S(t)")
            .setContentText("Contando pasos para el modelo")
            .setSmallIcon(android.R.drawable.ic_menu_directions)
            .setOngoing(true)
            .build()
        if (Build.VERSION.SDK_INT >= 34) startForeground(7, noti, ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH)
        else startForeground(7, noti)

        sm = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        sm.getDefaultSensor(Sensor.TYPE_STEP_COUNTER)?.let {
            sm.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL, 60_000_000)
        }
        alcance.launch {
            while (true) {
                delay(5 * 60_000L)
                subir()
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        sm.unregisterListener(this)
        alcance.launch { subir() }
        alcance.cancel()
        super.onDestroy()
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    @Synchronized
    override fun onSensorChanged(e: SensorEvent) {
        val acum = e.values[0].toLong()
        val p = getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val ultimo = p.getLong("ultimo_acum", -1L)
        val delta = when {
            ultimo < 0 -> 0L                   // primera lectura: solo referencia
            acum < ultimo -> acum              // el celular se reinicio
            else -> acum - ultimo
        }
        val cubetas = JSONObject(p.getString("cubetas", "{}") ?: "{}")
        if (delta > 0) {
            val minuto = (System.currentTimeMillis() / 60_000L).toString()
            cubetas.put(minuto, cubetas.optLong(minuto) + delta)
        }
        p.edit().putLong("ultimo_acum", acum).putString("cubetas", cubetas.toString()).apply()
    }

    private suspend fun subir() {
        val p = getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val cubetas = synchronized(this) { JSONObject(p.getString("cubetas", "{}") ?: "{}") }
        val minutoActual = System.currentTimeMillis() / 60_000L
        val listos = cubetas.keys().asSequence().filter { it.toLong() < minutoActual }.toList()
        if (listos.isEmpty()) return
        val muestras = JSONArray()
        listos.forEach { k ->
            muestras.put(JSONObject().put("t", Instant.ofEpochMilli(k.toLong() * 60_000L).toString())
                .put("pasos", cubetas.optLong(k)))
        }
        try {
            Api.pasos(this, muestras)
            synchronized(this) {
                val actual = JSONObject(p.getString("cubetas", "{}") ?: "{}")
                listos.forEach { actual.remove(it) }
                p.edit().putString("cubetas", actual.toString()).apply()
            }
        } catch (e: Exception) {
            // sin conexion: quedan guardados y se reintenta en 5 minutos
        }
    }
}
