package ar.utn.glucosa

import android.Manifest
import android.annotation.SuppressLint
import android.content.pm.PackageManager
import android.os.Build
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Looper
import android.webkit.JavascriptInterface
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import kotlinx.coroutines.delay

@SuppressLint("SetJavaScriptEnabled", "MissingPermission", "JavascriptInterface")
@Composable
fun PantallaCaminatas() {
    val ctx = LocalContext.current
    var activa by remember { mutableStateOf(ServicioCaminata.activa(ctx)) }
    var tic by remember { mutableIntStateOf(0) }
    var recargar by remember { mutableIntStateOf(0) }
    LaunchedEffect(activa) {
        while (activa) { delay(1000); tic++ }
    }
    val permisos = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { r ->
        if (r[Manifest.permission.ACCESS_FINE_LOCATION] == true) {
            ServicioCaminata.iniciar(ctx); activa = true
        } else Toast.makeText(ctx, "Sin permiso de ubicación precisa no se puede grabar el recorrido", Toast.LENGTH_LONG).show()
    }

    // ---- ubicacion actual para el mapa: el WebView no puede usar el GPS en una pagina http,
    // asi que la app la lee y se la pasa a la pagina (window.miUbicacion)
    var web by remember { mutableStateOf<WebView?>(null) }
    var hayPermiso by remember {
        mutableStateOf(ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED)
    }
    val pedirUbic = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { r ->
        hayPermiso = r[Manifest.permission.ACCESS_FINE_LOCATION] == true || r[Manifest.permission.ACCESS_COARSE_LOCATION] == true
    }
    LaunchedEffect(Unit) {
        if (!hayPermiso) pedirUbic.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
    }
    fun enviar(l: Location?) {
        if (l == null) return
        web?.post { web?.evaluateJavascript("window.miUbicacion && miUbicacion(${l.latitude},${l.longitude},${l.accuracy})", null) }
    }
    DisposableEffect(hayPermiso, web) {
        val lm = ctx.getSystemService(android.content.Context.LOCATION_SERVICE) as LocationManager
        val oyente = LocationListener { enviar(it) }
        if (hayPermiso && web != null) {
            try {
                for (prov in listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)) {
                    if (lm.isProviderEnabled(prov)) {
                        val u = lm.getLastKnownLocation(prov)
                        enviar(u)
                        lm.requestLocationUpdates(prov, 3_000L, 3f, oyente, Looper.getMainLooper())
                    }
                }
            } catch (e: SecurityException) { }
        }
        onDispose { try { lm.removeUpdates(oyente) } catch (e: Exception) { } }
    }

    Column(Modifier.fillMaxSize()) {
        Tarjeta("🚶 Caminata") {
            if (activa) {
                tic.let { }
                val seg = ((System.currentTimeMillis() - ServicioCaminata.inicioMs(ctx)) / 1000).coerceAtLeast(0)
                Row(verticalAlignment = Alignment.Bottom) {
                    Text("%d:%02d".format(seg / 60, seg % 60), fontSize = 40.sp, fontWeight = FontWeight.Bold, color = TEXTO)
                    Spacer(Modifier.width(12.dp))
                    Text("%.2f km · %d puntos GPS".format(ServicioCaminata.distanciaKm(ctx), ServicioCaminata.nPuntos(ctx)),
                        color = MUDO, fontSize = 14.sp, modifier = Modifier.padding(bottom = 8.dp))
                }
                Spacer(Modifier.height(8.dp))
                Button(onClick = { ServicioCaminata.terminar(ctx); activa = false; recargar++ },
                    colors = ButtonDefaults.buttonColors(containerColor = ROJO), modifier = Modifier.fillMaxWidth()) {
                    Text("⏹  Terminar caminata", fontSize = 16.sp)
                }
                Text("El recorrido se manda a la PC cada minuto. Podés bloquear el celular.", color = MUDO, fontSize = 12.sp,
                    modifier = Modifier.padding(top = 6.dp))
            } else {
                Button(onClick = {
                    val falta = mutableListOf<String>()
                    if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                        falta += Manifest.permission.ACCESS_FINE_LOCATION; falta += Manifest.permission.ACCESS_COARSE_LOCATION
                    }
                    if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
                        falta += Manifest.permission.POST_NOTIFICATIONS
                    if (falta.isEmpty()) { ServicioCaminata.iniciar(ctx); activa = true } else permisos.launch(falta.toTypedArray())
                }, colors = ButtonDefaults.buttonColors(containerColor = VERDE), modifier = Modifier.fillMaxWidth()) {
                    Text("▶  Iniciar caminata", fontSize = 16.sp, color = FONDO)
                }
                Text("Graba el GPS solo mientras está activa. Al terminar queda registrada como ejercicio, " +
                        "con su mapa y la glucosa durante el recorrido.", color = MUDO, fontSize = 12.sp,
                    modifier = Modifier.padding(top = 6.dp))
            }
        }
        Row(Modifier.padding(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { recargar++ }) { Text("Actualizar mapa") }
        }
        val url = Api.baseActiva(ctx) + "/caminatas?solo=1" + (if (Tema.claro.value) "&claro=1" else "")
        AndroidView(
            factory = { c ->
                WebView(c).apply {
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.textZoom = (100 * Lectura.escala.floatValue).toInt()
                    setBackgroundColor(FONDO.toArgb())
                    webViewClient = object : WebViewClient() {
                        override fun onPageFinished(view: WebView?, u: String?) {
                            // al terminar de cargar, mandar la ultima ubicacion conocida
                            if (hayPermiso) try {
                                val lm = ctx.getSystemService(android.content.Context.LOCATION_SERVICE) as LocationManager
                                val l = lm.getLastKnownLocation(LocationManager.GPS_PROVIDER)
                                    ?: lm.getLastKnownLocation(LocationManager.NETWORK_PROVIDER)
                                enviar(l)
                            } catch (e: SecurityException) { }
                        }
                    }
                    addJavascriptInterface(object {
                        @JavascriptInterface fun pedirUbicacion() {
                            if (!hayPermiso) post { pedirUbic.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)) }
                        }
                    }, "Android")
                    web = this
                    loadUrl(url)
                }
            },
            update = { w -> if (recargar > 0 && w.tag != recargar) { w.tag = recargar; w.loadUrl(url) } },
            modifier = Modifier.fillMaxWidth().weight(1f).padding(8.dp),
        )
    }
}
