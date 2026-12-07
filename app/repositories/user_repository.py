from app.repositories._memory import MemoryTable


class UserRepository(MemoryTable):
    def find_by_email(self, email):
        return next((u for u in self.all() if u.email == email), None)

    def delete_by_student_id(self, student_id):
        for u in self.all():
            if u.student_id == student_id:
                self.delete(u.id)

    def list(self):
        return self.all()
