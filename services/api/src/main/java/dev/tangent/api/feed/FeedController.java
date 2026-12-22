package dev.tangent.api.feed;

import dev.tangent.api.user.UserRepository;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class FeedController {

	private final FeedService feed;
	private final UserRepository users;

	public FeedController(FeedService feed, UserRepository users) {
		this.feed = feed;
		this.users = users;
	}

	/** Trails to start from, as a {@link Feed}: today's for everyone, or this person's if signed in. */
	@GetMapping(path = "/api/feed", produces = MediaType.APPLICATION_JSON_VALUE)
	public String feed(@AuthenticationPrincipal Jwt token) {
		return token == null ? feed.popular() : feed.personal(users.idFor(token));
	}
}
