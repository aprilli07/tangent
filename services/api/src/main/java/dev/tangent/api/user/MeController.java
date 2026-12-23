package dev.tangent.api.user;

import dev.tangent.api.feed.FeedService;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/me")
public class MeController {

	private final UserRepository users;
	private final FeedService feed;

	public MeController(UserRepository users, FeedService feed) {
		this.users = users;
		this.feed = feed;
	}

	/** Who is signed in. The app calls this after sign-in, which creates the user's row. */
	@GetMapping
	public UserRepository.User me(@AuthenticationPrincipal Jwt token) {
		return users.signedIn(token);
	}

	/** Deletes the account and all its data here. The app then removes the sign-in itself at Supabase. */
	@DeleteMapping
	@ResponseStatus(HttpStatus.NO_CONTENT)
	public void delete(@AuthenticationPrincipal Jwt token) {
		users.delete(token).ifPresent(feed::forget);
	}
}
