package ar.utn.glucosa

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import org.json.JSONObject

/**
 * Alertas de glucosa como notificaciones del celular. El reloj (Huawei Watch, Galaxy Watch,
 * Wear OS, Amazfit...) las muestra y vibra si en su app (Huawei Health, Zepp, Galaxy Wearable)
 * esta permitida la app "Glucosa S(t)". Se revisa cada minuto desde el servicio de fondo.
 *
 * Cada alerta avisa cuando la condicion empieza y, si sigue, la repite cada [repetirMin].
 */
object Alertas {
    private const val PREFS = "alertas"
    const val CANAL = "alertas_glucosa"

    data class Config(
        val activa: Boolean, val bajo: Int, val alto: Int, val pronostico: Boolean,
        val sinDatos: Boolean, val repetirMin: Int,
    )

    fun config(ctx: Context): Config {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        return Config(p.getBoolean("activa", false), p.getInt("bajo", 70), p.getInt("alto", 250),
            p.getBoolean("pronostico", true), p.getBoolean("sin_datos", true), p.getInt("repetir", 20))
    }

    fun guardar(ctx: Context, c: Config) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putBoolean("activa", c.activa).putInt("bajo", c.bajo).putInt("alto", c.alto)
            .putBoolean("pronostico", c.pronostico).putBoolean("sin_datos", c.sinDatos)
            .putInt("repetir", c.repetirMin).apply()
    }

    fun crearCanal(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        val ch = NotificationChannel(CANAL, "Alertas de glucosa", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "Glucosa baja, alta, pronóstico bajo y falta de datos"
            enableVibration(true)
            vibrationPattern = longArrayOf(0, 400, 200, 400, 200, 800)
            setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION),
                AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT).build())
        }
        nm.createNotificationChannel(ch)
    }

    fun notificar(ctx: Context, id: Int, titulo: String, texto: String) {
        crearCanal(ctx)
        val abrir = PendingIntent.getActivity(ctx, id, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val n = Notification.Builder(ctx, CANAL)
            .setContentTitle(titulo)
            .setContentText(texto)
            .setStyle(Notification.BigTextStyle().bigText(texto))
            .setSmallIcon(android.R.drawable.stat_sys_warning)
            .setCategory(Notification.CATEGORY_ALARM)
            .setContentIntent(abrir)
            .setAutoCancel(true)
            .build()
        try { ctx.getSystemService(NotificationManager::class.java).notify(id, n) } catch (e: SecurityException) { }
    }

    /** Aplica una regla: avisa al empezar y cada repetirMin mientras siga. */
    private fun regla(ctx: Context, clave: String, id: Int, activa: Boolean, repetirMin: Int, titulo: () -> String, texto: () -> String) {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val ahora = System.currentTimeMillis()
        if (!activa) {
            if (p.getLong("ult_$clave", 0L) != 0L) {
                p.edit().putLong("ult_$clave", 0L).apply()
                ctx.getSystemService(NotificationManager::class.java).cancel(id)
            }
            return
        }
        val ult = p.getLong("ult_$clave", 0L)
        if (ult == 0L || ahora - ult >= repetirMin * 60_000L) {
            notificar(ctx, id, titulo(), texto())
            p.edit().putLong("ult_$clave", ahora).apply()
        }
    }

    /** Se llama cada minuto. Devuelve un resumen para depurar. */
    suspend fun revisar(ctx: Context): String {
        val c = config(ctx)
        if (!c.activa) return "inactiva"
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val d: JSONObject = try {
            JSONObject(Api.estadoHa(ctx)).also { p.edit().putLong("ult_ok", System.currentTimeMillis()).apply() }
        } catch (e: Exception) {
            val sinPc = (System.currentTimeMillis() - p.getLong("ult_ok", System.currentTimeMillis())) / 60_000L
            regla(ctx, "sin_pc", 104, c.sinDatos && sinPc >= 20, 60,
                { "Glucosa: sin conexión con la PC" }, { "Hace $sinPc min que el celular no llega a la PC (wifi o Tailscale)." })
            return "sin conexion"
        }
        regla(ctx, "sin_pc", 104, false, 60, { "" }, { "" })
        val g = if (d.isNull("glucosa")) null else d.optDouble("glucosa")
        val tend = d.optString("tendencia_texto", "")
        val flecha = mapOf("1" to "↓", "2" to "↘", "3" to "→", "4" to "↗", "5" to "↑")[d.optString("tendencia")] ?: ""
        val minSin = if (d.isNull("minutos_desde_lectura")) 999.0 else d.optDouble("minutos_desde_lectura")
        val p30 = if (d.isNull("pronostico_30")) null else d.optDouble("pronostico_30")
        val fresca = minSin < 20 && g != null

        regla(ctx, "baja", 101, fresca && g!! < c.bajo, 10,
            { "Glucosa baja ${g!!.toInt()} $flecha" }, { "${g!!.toInt()} mg/dL, $tend. Umbral ${c.bajo}." })
        regla(ctx, "alta", 102, fresca && g!! > c.alto, c.repetirMin,
            { "Glucosa alta ${g!!.toInt()} $flecha" }, { "${g!!.toInt()} mg/dL, $tend. Umbral ${c.alto}." })
        regla(ctx, "pron", 103, c.pronostico && fresca && g!! >= c.bajo && p30 != null && p30 < c.bajo, c.repetirMin,
            { "Posible baja en 30′" }, { "Ahora ${g!!.toInt()} $flecha; el modelo estima ${p30!!.toInt()} en 30 min. Verificá con el sensor." })
        regla(ctx, "sin_datos", 105, c.sinDatos && minSin >= 20 && minSin < 999, 60,
            { "Glucosa: sin lecturas" }, { "Hace ${minSin.toInt()} min que no llegan lecturas del sensor." })
        return "ok G=$g"
    }
}
