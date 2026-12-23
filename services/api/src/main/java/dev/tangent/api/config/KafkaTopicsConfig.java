package dev.tangent.api.config;

import org.apache.kafka.clients.admin.NewTopic;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import java.time.Duration;
import java.util.stream.Stream;

import org.springframework.kafka.config.TopicBuilder;
import org.springframework.kafka.core.KafkaAdmin;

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
	KafkaAdmin.NewTopics mediaContentTopics(TangentProperties props) {
		return new KafkaAdmin.NewTopics(props.topics().mediaContentTopics().stream()
			.flatMap(t -> Stream.of(t, t + "-dlt"))
			.map(t -> TopicBuilder.name(t).partitions(PARTITIONS).build())
			.toArray(NewTopic[]::new));
	}

	@Bean
	KafkaAdmin.NewTopics contentLinkedTopics(TangentProperties props) {
		String topic = props.topics().contentLinked();
		return new KafkaAdmin.NewTopics(TopicBuilder.name(topic).partitions(PARTITIONS).build(),
				TopicBuilder.name(topic + "-dlt").partitions(PARTITIONS).build());
	}

	@Bean
	KafkaAdmin.NewTopics userEventsTopics(TangentProperties props) {
		String topic = props.topics().userEvents();
		// A month, in daily files so old ones really go: deleted people's events must (UserRepository.delete).
		return new KafkaAdmin.NewTopics(TopicBuilder.name(topic).partitions(PARTITIONS)
			.config("retention.ms", String.valueOf(Duration.ofDays(30).toMillis()))
			.config("segment.ms", String.valueOf(Duration.ofDays(1).toMillis())).build(),
				TopicBuilder.name(topic + "-dlt").partitions(PARTITIONS).build());
	}
}
