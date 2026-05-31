const form = document.querySelector(".demo");
const input = form.querySelector("input");

const avatarImg = document.querySelector(".avatar img");
const portraitImg = document.querySelector(".portrait img")

form.addEventListener('submit', async (event) => {
    event.preventDefault();

    let username = input.value
    if (username.length < 3) return

    avatarImg.src = "/avatar/" + username;
    portraitImg.src = "/portrait/" + username;
});