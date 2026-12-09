package org.musicstats

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.Proxy
import java.net.SocketTimeoutException
import java.net.URL
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory

object LanUpload {
    private const val PORT = 8765

    fun send(context: Context): Int {
        val pairing = context.assets.open("musicstats-lan.json").bufferedReader().use {
            JSONObject(it.readText())
        }
        val certificate = CertificateFactory.getInstance("X.509").generateCertificate(
            pairing.getString("certificate").byteInputStream()
        ) as X509Certificate
        val fingerprint = MessageDigest.getInstance("SHA-256").digest(certificate.encoded)
            .joinToString("") { "%02x".format(it) }
        val store = KeyStore.getInstance(KeyStore.getDefaultType()).apply {
            load(null, null)
            setCertificateEntry("pc", certificate)
        }
        val trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).apply {
            init(store)
        }
        val tls = SSLContext.getInstance("TLS").apply { init(null, trust.trustManagers, null) }.socketFactory
        val token = pairing.getString("token")
        val prefs = context.getSharedPreferences("settings", Context.MODE_PRIVATE)
        fun open(host: String, path: String): HttpsURLConnection {
            val url = URL("https://$host:$PORT$path")
            return (url.openConnection(Proxy.NO_PROXY) as HttpsURLConnection).apply {
                sslSocketFactory = tls
                // The exact PC certificate identifies it even when its DHCP address changes.
                hostnameVerifier = javax.net.ssl.HostnameVerifier { _, session ->
                    session.peerCertificates.firstOrNull() == certificate
                }
                instanceFollowRedirects = false
                setRequestProperty("Authorization", "Bearer $token")
            }
        }
        fun ready(host: String): Boolean {
            val connection = open(host, "/health")
            return try {
                connection.connectTimeout = 1_200
                connection.readTimeout = 2_000
                connection.responseCode == 200 && connection.inputStream.bufferedReader().use {
                    JSONObject(it.readText()).optString("status") == "ok"
                }
            } catch (_: java.io.IOException) { false }
            finally { connection.disconnect() }
        }

        val previous = prefs.getString("lan_pc", null)
        val addresses = listOfNotNull(previous, pairing.optString("address").takeIf { it.isNotBlank() })
        val host = addresses.distinct().firstOrNull(::ready)
            ?: discover(context, fingerprint)?.takeIf(::ready)
            ?: error("ПК не найден. Проверьте Wi-Fi и запустите Start-MusicStats.bat на ПК.")
        prefs.edit().putString("lan_pc", host).apply()
        return Upload.send(context, "lan:$fingerprint", open = { open(host, "/api/v1/events") })
    }

    private fun discover(context: Context, fingerprint: String): String? {
        val connectivity = context.getSystemService(ConnectivityManager::class.java)
        @Suppress("DEPRECATION")
        val network = connectivity.allNetworks.firstOrNull {
            connectivity.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
        }
        val broadcasts = connectivity.getLinkProperties(network ?: connectivity.activeNetwork)
            ?.linkAddresses.orEmpty().mapNotNull { link ->
                val address = link.address as? Inet4Address ?: return@mapNotNull null
                if (link.prefixLength !in 1..30) return@mapNotNull null
                val bytes = address.address
                for (i in link.prefixLength until 32) {
                    bytes[i / 8] = (bytes[i / 8].toInt() or (1 shl (7 - i % 8))).toByte()
                }
                InetAddress.getByAddress(bytes)
            } + InetAddress.getByName("255.255.255.255")
        val request = "MUSICSTATS_DISCOVER_V1".toByteArray(Charsets.US_ASCII)
        val expected = "MUSICSTATS_PC_V1 $fingerprint "
        return DatagramSocket().use { socket ->
            network?.bindSocket(socket)
            socket.broadcast = true
            for (address in broadcasts.distinct()) {
                try { socket.send(DatagramPacket(request, request.size, address, PORT)) }
                catch (_: java.io.IOException) { continue }
            }
            val deadline = android.os.SystemClock.elapsedRealtime() + 2_000
            val packet = DatagramPacket(ByteArray(256), 256)
            while (true) {
                val remaining = deadline - android.os.SystemClock.elapsedRealtime()
                if (remaining <= 0) break
                socket.soTimeout = remaining.toInt()
                packet.length = packet.data.size
                try { socket.receive(packet) } catch (_: SocketTimeoutException) { break }
                val reply = String(packet.data, 0, packet.length, Charsets.US_ASCII)
                val host = packet.address.hostAddress
                if (reply == expected + host) return@use host
            }
            null
        }
    }
}
