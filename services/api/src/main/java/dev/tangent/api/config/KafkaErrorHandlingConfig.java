package dev.tangent.api.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.listener.CommonErrorHandler;
import org.springframework.kafka.listener.DeadLetterPublishingRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.util.backoff.FixedBackOff;
import tools.jackson.core.JacksonException;

/**
 * Retry transient failures (e.g. Postgres briefly down) a few times, then park the record on
 * "<topic>-dlt" so one bad message never blocks the partition. Malformed JSON is not retried.
 */
@Configuration
public class KafkaErrorHandlingConfig {

	@Bean
	CommonErrorHandler kafkaErrorHandler(KafkaTemplate<String, String> template) {
		var handler = new DefaultErrorHandler(new DeadLetterPublishingRecoverer(template), new FixedBackOff(1000L, 3));
		handler.addNotRetryableExceptions(JacksonException.class, IllegalArgumentException.class);
		return handler;
	}
}
