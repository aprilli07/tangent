package dev.tangent.api.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.time.Instant;
import java.util.Date;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.ECDSASigner;
import com.nimbusds.jose.jwk.Curve;
import com.nimbusds.jose.jwk.ECKey;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.gen.ECKeyGenerator;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.security.oauth2.jwt.JwtException;

/** Checks real signatures against a local stand-in for Supabase's public key page. */
class SecurityConfigTest {

	private static HttpServer supabase;
	private static ECKey key;
	private static String url;
	private static JwtDecoder decoder;

	@BeforeAll
	static void start() throws Exception {
		key = new ECKeyGenerator(Curve.P_256).keyID("k1").generate();
		byte[] keys = new JWKSet(key.toPublicJWK()).toString().getBytes();
		supabase = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
		supabase.createContext("/auth/v1/.well-known/jwks.json", exchange -> {
			exchange.getResponseHeaders().add("Content-Type", "application/json");
			exchange.sendResponseHeaders(200, keys.length);
			exchange.getResponseBody().write(keys);
			exchange.close();
		});
		supabase.start();
		url = "http://localhost:" + supabase.getAddress().getPort();
		decoder = SecurityConfig.decoder(url + "/");
	}

	@AfterAll
	static void stop() {
		supabase.stop(0);
	}

	private static String token(ECKey signer, String issuer, String audience, Instant expires) throws Exception {
		var jwt = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.ES256).keyID("k1").build(),
				new JWTClaimsSet.Builder().subject("user-1")
					.issuer(issuer)
					.audience(audience)
					.expirationTime(Date.from(expires))
					.build());
		jwt.sign(new ECDSASigner(signer));
		return jwt.serialize();
	}

	@Test
	void acceptsAProjectTokenAndRefusesEverythingElse() throws Exception {
		String issuer = url + "/auth/v1";
		Instant later = Instant.now().plusSeconds(3600);
		var stranger = new ECKeyGenerator(Curve.P_256).keyID("k1").generate();

		assertThat(decoder.decode(token(key, issuer, "authenticated", later)).getSubject()).isEqualTo("user-1");
		for (String bad : new String[] { token(stranger, issuer, "authenticated", later),
				token(key, "https://other.supabase.co/auth/v1", "authenticated", later),
				token(key, issuer, "anon", later),
				token(key, issuer, "authenticated", Instant.now().minusSeconds(3600)) }) {
			assertThatThrownBy(() -> decoder.decode(bad)).isInstanceOf(JwtException.class);
		}
	}

	@Test
	void nobodySignsInWhenSupabaseIsNotSetUp() throws Exception {
		String good = token(key, url + "/auth/v1", "authenticated", Instant.now().plusSeconds(3600));
		assertThatThrownBy(() -> SecurityConfig.decoder("").decode(good)).hasMessageContaining("SUPABASE_URL");
	}
}
