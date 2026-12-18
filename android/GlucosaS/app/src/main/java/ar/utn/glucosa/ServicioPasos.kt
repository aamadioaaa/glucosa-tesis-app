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
 * Ademas, cada minuto revisa las alertas de glucosa (Alertas.kt) si estan activadas: el mismo
 * servicio sirve para las dos cosas y queda corriendo si cualquiera de las dos esta prendida.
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

        /** Arranca o para el servicio segun haga falta (pasos o alertas). */
        fun actualizar(ctx: Context) {
            if (activo(ctx) || Alertas.config(ctx).activa) {
                ctx.stopService(Intent(ctx, ServicioPasos::class.java)); iniciar(ctx)
            } else detener(ctx)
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
            .setContentText(listOfNotNull(if (activo(this)) "contando pasos" else null,
                if (Alertas.config(this).activa) "alertas de glucosa activas" else null).joinToString(" · ")
                .replaceFirstChar { it.uppercase() }.ifEmpty { "En segundo plano" })
            .setSmallIcon(android.R.drawable.ic_menu_directions)
            .setOngoing(true)
            .build()
        if (Build.VERSION.SDK_INT >= 34) startForeground(7, noti, ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH)
        else startForeground(7, noti)

        sm = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        if (activo(this)) sm.getDefaultSensor(Sensor.TYPE_STEP_COUNTER)?.let {
            sm.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL, 60_000_000)
        }
        Alertas.crearCanal(this)
        alcance.launch {
            while (true) {
                try { Alertas.revisar(this@ServicioPasos) } catch (e: Exception) { }
                // pesadas de la balanza que quedaron guardadas en el celular: mandarlas apenas la PC responda
                try { Balanza.enviar(this@ServicioPasos) } catch (e: Exception) { }
                delay(60_000L)
            }
        }
        alcance.launch {
            while (true) {
                delay(5 * 60_000L)
                if (activo(this@ServicioPasos)) subir()
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        sm.unregisterListener(this)
        if (activo(this)) alcance.launch { subir() }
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
