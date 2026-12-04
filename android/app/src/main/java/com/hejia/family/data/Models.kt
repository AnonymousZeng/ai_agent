package com.hejia.family.data

data class FamilyUser(
    val id: Int,
    val name: String,
    val username: String = "",
    val role: String
)

data class AuthResult(
    val token: String,
    val user: FamilyUser
)

data class HealthProfile(
    val id: Int,
    val name: String,
    val relation: String,
    val birthDate: String,
    val ageLabel: String,
    val allergies: String,
    val bloodType: String,
    val hospital: String,
    val notes: String
)

data class HealthEvent(
    val id: Int,
    val profileId: Int,
    val profileName: String,
    val kind: String,
    val title: String,
    val eventDate: String,
    val details: String,
    val nextDueDate: String
)

data class FamilyTodo(
    val id: Int,
    val title: String,
    val note: String,
    val dueAt: Long,
    val dueLabel: String,
    val priority: String,
    val status: String,
    val overdue: Boolean
) {
    val isDone: Boolean get() = status == "done"
}

data class GroceryItem(
    val id: Int,
    val name: String,
    val category: String,
    val bought: Boolean,
    val addedBy: String
)

data class ChatMessage(
    val id: Long,
    val senderName: String,
    val role: String, // "user" or "assistant"
    val content: String,
    val createdAt: Long,
    val actionsTaken: List<String> = emptyList()
)

data class FamilyHomeData(
    val user: FamilyUser,
    val members: List<FamilyUser>,
    val profiles: List<HealthProfile>,
    val healthEvents: List<HealthEvent>,
    val upcomingHealth: List<HealthEvent>,
    val todos: List<FamilyTodo>,
    val groceries: List<GroceryItem>,
    val chatHistory: List<ChatMessage>
)

data class ChatReply(
    val reply: String,
    val actionsTaken: List<String>
)
