package dev.tangent.api.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.oauth2.core.DelegatingOAuth2TokenValidator;
import org.springframework.security.oauth2.jose.jws.SignatureAlgorithm;
import org.springframework.security.oauth2.jwt.BadJwtException;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.security.oauth2.jwt.JwtClaimNames;
import org.springframework.security.oauth2.jwt.JwtClaimValidator;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.security.oauth2.jwt.JwtValidators;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.security.web.SecurityFilterChain;

import java.util.Collection;

/**
 * Supabase signs people in and gives the app a token; the API only checks it. Reading trails needs no
 * account, so those paths are open. Anything not listed needs a sign-in, so a new endpoint is private
 * until someone decides otherwise. A bad or expired token is refused (401) on open paths too.
 */
@Configuration
public class SecurityConfig {

	@Bean
	SecurityFilterChain api(HttpSecurity http) throws Exception {
		return http
			.authorizeHttpRequests(paths -> paths
				.requestMatchers("/api/concepts/**", "/api/trails/**", "/api/bridges/**", "/api/events/**",
						"/api/onboarding/**", "/api/trending/**", "/api/feed", "/actuator/health", "/error")
				.permitAll()
				.anyRequest()
				.authenticated())
			.oauth2ResourceServer(server -> server.jwt(Customizer.withDefaults()))
			.cors(Customizer.withDefaults()) // the rules in WebConfig
			.csrf(csrf -> csrf.disable()) // no cookies: the token is sent in a header, which other sites can't do
			.sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
			.build();
	}

	@Bean
	JwtDecoder jwtDecoder(TangentProperties props) {
		return decoder(props.supabaseUrl());
	}

	/**
	 * Accepts unexpired tokens that this Supabase project signed for a signed-in user. The public keys
	 * are fetched when the first token arrives, so the API starts without a network.
	 */
	static JwtDecoder decoder(String supabaseUrl) {
		if (supabaseUrl == null || supabaseUrl.isBlank()) {
			return token -> {
				throw new BadJwtException("Sign-in is not set up: SUPABASE_URL is blank");
			};
		}
		String issuer = supabaseUrl.strip().replaceAll("/+$", "") + "/auth/v1";
		var decoder = NimbusJwtDecoder.withJwkSetUri(issuer + "/.well-known/jwks.json")
			.jwsAlgorithm(SignatureAlgorithm.ES256)
			.build();
		decoder.setJwtValidator(new DelegatingOAuth2TokenValidator<Jwt>(JwtValidators.createDefaultWithIssuer(issuer),
				new JwtClaimValidator<Collection<String>>(JwtClaimNames.AUD,
						aud -> aud != null && aud.contains("authenticated"))));
		return decoder;
	}
}
