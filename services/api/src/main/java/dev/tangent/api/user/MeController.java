package dev.tangent.api.user;

import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/me")
public class MeController {

	private final UserRepository users;

	public MeController(UserRepository users) {
		this.users = users;
	}

	/** Who is signed in. The app calls this after sign-in, which creates the user's row. */
	@GetMapping
	public UserRepository.User me(@AuthenticationPrincipal Jwt token) {
		return users.signedIn(token);
	}
}
