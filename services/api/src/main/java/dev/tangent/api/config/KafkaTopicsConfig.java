package dev.tangent.api.config;

import org.apache.kafka.clients.admin.NewTopic;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.config.TopicBuilder;

/**
 * Topics this service consumes or produces, created at startup if missing (KafkaAdmin). The
 * dead-letter topic must have at least as many partitions as its source, because
 * DeadLetterPublishingRecoverer writes to the same partition number. Spring Kafka 4 names it
 * "<topic>-dlt".
 */
@Configuration
public class KafkaTopicsConfig {

	static final int PARTITIONS = 3;

	@Bean
	NewTopic wikipediaContentTopic(TangentProperties props) {
		return TopicBuilder.name(props.topics().wikipediaContent()).partitions(PARTITIONS).build();
	}

	@Bean
	NewTopic wikipediaContentDlt(TangentProperties props) {
		return TopicBuilder.name(props.topics().wikipediaContent() + "-dlt").partitions(PARTITIONS).build();
	}

	@Bean
	NewTopic userEventsTopic(TangentProperties props) {
		return TopicBuilder.name(props.topics().userEvents()).partitions(PARTITIONS).build();
	}
}
