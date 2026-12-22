package dev.tangent.api.knowledge;

import java.util.List;

import dev.tangent.api.user.UserRepository;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.validation.annotation.Validated;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/me/frontier")
@Validated
public class FrontierController {

	private final KnowledgeService knowledge;
	private final UserRepository users;

	public FrontierController(KnowledgeService knowledge, UserRepository users) {
		this.knowledge = knowledge;
		this.users = users;
	}

	/** Topics just beyond what the signed-in person knows. */
	@GetMapping
	public List<KnowledgeService.Suggestion> frontier(@AuthenticationPrincipal Jwt token,
			@RequestParam(defaultValue = "8") @Min(1) @Max(50) int limit) {
		return knowledge.frontier(users.idFor(token), limit);
	}
}
