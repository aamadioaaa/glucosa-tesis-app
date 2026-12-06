package ar.utn.glucosa

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.IBinder
import android.os.Looper
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.time.Instant
import java.util.Date
import java.util.Locale

/**
 * Graba el recorrido GPS de una caminata mientras esta activa (boton iniciar/terminar).
 * Un punto cada ~5 s o 5 m. Manda el recorrido acumulado a la PC cada minuto (mismo id) y
 * al terminar con estado "terminada". Si no hay conexion, queda pendiente y se reintenta.
 */
class ServicioCaminata : Service(), LocationListener {
    private lateinit var lm: LocationManager
    private var subida: Job? = null

    companion object {
        private const val CANAL = "caminata"
        private const val PREFS = "caminata"
        private val alcance = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        private fun p(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        fun activa(ctx: Context) = p(ctx).getBoolean("activa", false)
        fun inicioMs(ctx: Context) = p(ctx).getLong("inicio", 0L)
        fun nPuntos(ctx: Context) = JSONArray(p(ctx).getString("puntos", "[]") ?: "[]").length()

        fun distanciaKm(ctx: Context): Double {
            val a = JSONArray(p(ctx).getString("puntos", "[]") ?: "[]")
            var d = 0.0
            val r = FloatArray(1)
            for (i in 1 until a.length()) {
                val x = a.getJSONArray(i - 1); val y = a.getJSONArray(i)
                if (y.optDouble(4, 0.0) > 40) continue
                Location.distanceBetween(x.getDouble(1), x.getDouble(2), y.getDouble(1), y.getDouble(2), r)
                d += r[0]
            }
            return d / 1000
        }

        fun iniciar(ctx: Context) {
            val id = SimpleDateFormat("yyyyMMddHHmmss", Locale.US).format(Date())
            p(ctx).edit().putBoolean("activa", true).putString("id", id).putLong("inicio", System.currentTimeMillis())
                .putString("puntos", "[]").apply()
            ctx.startForegroundService(Intent(ctx, ServicioCaminata::class.java))
        }

        fun terminar(ctx: Context) {
            p(ctx).edit().putBoolean("activa", false).putLong("fin", System.currentTimeMillis())
                .putBoolean("pendiente", true).apply()
            ctx.stopService(Intent(ctx, ServicioCaminata::class.java))
            alcance.launch { subirFinal(ctx.applicationContext) }
        }

        private fun cuerpo(ctx: Context, estado: String): JSONObject {
            val q = p(ctx)
            val o = JSONObject().put("id", q.getString("id", ""))
                .put("estado", estado)
                .put("inicio_utc", Instant.ofEpochMilli(q.getLong("inicio", 0L)).toString())
                .put("puntos", JSONArray(q.getString("puntos", "[]") ?: "[]"))
            if (estado == "terminada") o.put("fin_utc", Instant.ofEpochMilli(q.getLong("fin", System.currentTimeMillis())).toString())
            return o
        }

        /** Reintenta la subida final si quedo pendiente (se llama tambien al abrir la app). */
        suspend fun subirFinal(ctx: Context) {
            val q = p(ctx)
            if (!q.getBoolean("pendiente", false)) return
            for (intento in 0 until 5) {
                try {
                    Api.caminata(ctx, cuerpo(ctx, "terminada"))
                    q.edit().putBoolean("pendiente", false).apply()
                    return
                } catch (e: Exception) {
                    delay(30_000L)
                }
            }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    @SuppressLint("MissingPermission")
    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CANAL, "Caminata", NotificationManager.IMPORTANCE_LOW))
        val abrir = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE)
        val noti = Notification.Builder(this, CANAL)
            .setContentTitle("Caminata en curso")
            .setContentText("Grabando el recorrido · tocá para abrir y terminar")
            .setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setContentIntent(abrir)
            .setOngoing(true)
            .build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(8, noti, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
        else startForeground(8, noti)
        lm = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        try {
            lm.requestLocationUpdates(LocationManager.GPS_PROVIDER, 5_000L, 5f, this, Looper.getMainLooper())
        } catch (e: Exception) {
            // sin GPS o sin permiso: queda solo el tiempo y los pasos
        }
        subida = alcance.launch {
            while (true) {
                delay(60_000L)
                if (!activa(this@ServicioCaminata)) break
                try { Api.caminata(this@ServicioCaminata, cuerpo(this@ServicioCaminata, "en curso")) } catch (e: Exception) { }
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        try { lm.removeUpdates(this) } catch (e: Exception) { }
        subida?.cancel()
        super.onDestroy()
    }

    @Synchronized
    override fun onLocationChanged(l: Location) {
        val q = p(this)
        if (!q.getBoolean("activa", false)) return
        val a = JSONArray(q.getString("puntos", "[]") ?: "[]")
        a.put(JSONArray().put(l.time / 1000.0).put(l.latitude).put(l.longitude)
            .put(if (l.hasAltitude()) l.altitude else JSONObject.NULL)
            .put(if (l.hasAccuracy()) l.accuracy.toDouble() else JSONObject.NULL))
        q.edit().putString("puntos", a.toString()).apply()
    }

    @Deprecated("API vieja")
    override fun onStatusChanged(provider: String?, status: Int, extras: android.os.Bundle?) {}
    override fun onProviderEnabled(provider: String) {}
    override fun onProviderDisabled(provider: String) {}
}
